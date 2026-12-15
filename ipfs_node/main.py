import json
import logging
import os

import httpx
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response

from ipfs_node.storage import (
    DEFAULT_CHUNK_SIZE,
    PostgresStorage,
    assemble_file,
    calculate_cid,
    create_manifest,
    serialize_manifest,
    split_into_chunks,
)

# адрес базы PostgreSQL приходит из переменных окружения Docker Compose
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("Не задана переменная окружения DATABASE_URL") # RuntimeError это тип ошибки

# адрес общего реестра IPFS нод (сервиса, в котором хранятся адреса всех нод)
REGISTRY_URL = os.getenv("REGISTRY_URL", "").rstrip("/")

# адрес текущей IPFS ноды, чтобы зарегистрировать её в общем списке
NODE_URL = os.getenv("IPFS_NODE_URL", "").rstrip("/")

# размер одного чанка, если переменная не задана, используется значение по умолчанию из storage.py
# str() нужен, чтобы значение DEFAULT_CHUNK_SIZE можно было передать в getenv как строку
CHUNK_SIZE = int(os.getenv("IPFS_CHUNK_SIZE", str(DEFAULT_CHUNK_SIZE)))

# логирование событий сервиса, чтобы записывать сообщения о работе ноды в логи
# basicConfig указывает, какие сообщения записывать
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__) # получаем логгер для текущего файла

# создаём объект хранилища PostgreSQL
# при создании объекта автоматически создаются таблицы blocks и manifests
storage = PostgresStorage(DATABASE_URL)

# создаём приложение FastAPI и задаём название и описание для Swagger
app = FastAPI(title="Mini IPFS Node", description="Упрощённое хранилище файлов по содержимому")
# регистрируем IPFS-ноду в общем реестре при запуске
@app.on_event("startup") # указывает FastAPI выполнить функцию при запуске приложения
async def register_node(): # отправляет запрос в Registry
    async with httpx.AsyncClient() as client:
        await client.post(
            f"{REGISTRY_URL}/nodes", # передаёт адрес текущей ноды
            json={"url": NODE_URL},
        )

# получаем список других IPFS нод из реестра
async def get_peers():
    # HTTP клиент будет ждать ответ от сервера не дольше 10 секунд
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{REGISTRY_URL}/nodes")
        response.raise_for_status()

        # исключаем из списка текущую ноду
        return [
            node for node in response.json()["nodes"]
            if node != NODE_URL
        ]

# функция для передачи файла на соседние ноды
# передаём не исходный файл целиком, а его отдельные блоки и манифест
async def replicate_to_peer(cid, manifest, chunks):

    # создаём асинхронный HTTP-клиент для отправки запросов другой ноде
    async with httpx.AsyncClient(timeout=10.0) as client:
        peers = await get_peers()

        for peer in peers:

            # сначала передаём сами блоки, затем манифест, который на них ссылается
            for chunk in chunks:

                # вычисляем CID текущего чанка
                block_cid = calculate_cid(chunk)

                # отправляем блок на соседнюю ноду через PUT-запрос
                response = await client.put(
                    f"{peer}/blocks/{block_cid}",
                    content=chunk,
                    headers={"Content-Type": "application/octet-stream"},
                )

                # проверяем, что соседняя нода успешно приняла блок
                response.raise_for_status()

            # преобразуем манифест в байты перед отправкой
            manifest_bytes = serialize_manifest(manifest)

            # отправляем манифест на соседнюю ноду
            response = await client.put(
                f"{peer}/manifests/{cid}",
                content=manifest_bytes,
                headers={"Content-Type": "application/octet-stream"},
            )

            # проверяем, что манифест успешно принят
            response.raise_for_status()

            # записываем в лог информацию об успешной репликации
            logger.info("Файл успешно загружен")


# функция для получения отсутствующего блока или манифеста у соседней ноды
# path содержит адрес нужного ресурса, например /blocks/ или /manifests/
async def fetch_from_peer(path):
    peers = await get_peers()

    # создаём асинхронный HTTP-клиент для отправки GET-запроса
    async with httpx.AsyncClient(timeout=10.0) as client:
        for peer in peers:
            try:
                response = await client.get(f"{peer}{path}")

                # если соседняя нода не нашла ресурс, проверяем следующую
                if response.status_code == 404:
                    continue

                # проверяем, что запрос завершился успешно
                response.raise_for_status()

                # возвращаем полученное содержимое в виде байтов
                return response.content

            # обрабатываем ошибки при выполнении HTTP-запроса
            except httpx.HTTPError as error:
                logger.warning("Не удалось получить данные от соседней ноды")
    return None

# endpoint для проверки доступности ноды
# его использует Docker для проверки состояния контейнера, а пользователь может открыть его вручную
@app.get("/health")
async def health():
    # возвращаем ответ, что нода работает
    return {"status": "ok"}

# endpoint для загрузки файла
# принимает файл через multipart/form-data, делит его на чанки и возвращает CID манифеста
@app.put("/files")
async def upload_file(file: UploadFile = File(...)):

    # читаем содержимое загруженного файла в байты
    file_data = await file.read()

    # делим исходные байты на чанки заданного размера
    chunks = split_into_chunks(file_data, CHUNK_SIZE)

    # создаём манифест со списком CID всех чанков и размером исходного файла
    manifest = create_manifest(chunks)

    # каждый чанк сохраняется отдельно по хэшу его байтов
    for chunk in chunks:
        storage.save_block(calculate_cid(chunk), chunk)

    # CID всего файла = хэш JSON-манифеста
    manifest_data = serialize_manifest(manifest)
    file_cid = calculate_cid(manifest_data)

    # сохраняем манифест в PostgreSQL
    storage.save_manifest(file_cid, manifest)

    # репликация выполняется до ответа, чтобы второй узел уже имел весь файл
    try:
        await replicate_to_peer(file_cid, manifest, chunks)

    # если при передаче соседней ноде возникла HTTP-ошибка, возвращаем ошибку 502
    except httpx.HTTPError as error:
        logger.exception("Ошибка репликации файла")
        raise HTTPException(status_code=502, detail="Не удалось передать файл ноде-напарнику") from error

    # записываем в лог информацию о загруженном файле
    logger.info("Загружен файл")

    # возвращаем CID файла и его исходное имя
    return {"cid": file_cid, "filename": file.filename or "uploaded-file"}

# endpoint для получения манифеста по его CID
# сначала ищем манифест на текущей ноде, а если его нет, обращаемся к соседней
@app.get("/manifests/{cid}")
async def get_manifest(cid):

    # пытаемся получить манифест из локального хранилища
    manifest = storage.get_manifest(cid)

    # если манифест найден локально, сразу возвращаем его
    if manifest is not None:
        return manifest

    # если локально манифеста нет, запрашиваем его у соседней ноды
    peer_data = await fetch_from_peer(f"/manifests/{cid}")

    # если соседняя нода тоже не нашла манифест, возвращаем ошибку 404
    if peer_data is None:
        raise HTTPException(status_code=404, detail="Манифест не найден")

    # проверяем, что полученные байты действительно соответствуют запрошенному CID
    if calculate_cid(peer_data) != cid:
        raise HTTPException(status_code=502, detail="Напарник вернул манифест с неверным CID")

    # преобразуем полученные байты в текст и затем в python-словарь
    manifest = json.loads(peer_data.decode("utf-8"))

    # сохраняем полученный манифест на текущей ноде, чтобы в следующий раз он был доступен локально
    storage.save_manifest(cid, manifest)

    # возвращаем найденный манифест
    return manifest

# endpoint для получения отдельного блока по его CID
# если блока нет локально, скачиваем его у соседней ноды и сохраняем у себя
@app.get("/blocks/{cid}")
async def get_block(cid):

    # сначала пытаемся получить блок из локального хранилища
    block = storage.get_block(cid)

    # если локально блока нет, запрашиваем его у соседней ноды
    if block is None:
        block = await fetch_from_peer(f"/blocks/{cid}")

        # если соседняя нода тоже не нашла блок, возвращаем ошибку 404
        if block is None:
            raise HTTPException(status_code=404, detail="Блок не найден")

        # проверяем, что полученные байты соответствуют запрошенному CID
        if calculate_cid(block) != cid:
            raise HTTPException(status_code=502, detail="Напарник вернул блок с неверным CID")

        # сохраняем полученный блок локально
        storage.save_block(cid, block)

    # возвращаем содержимое блока в виде двоичных данных
    return Response(content=block, media_type="application/octet-stream")

# внутренний endpoint для приёма блока от соседней ноды
# используется при репликации, а не для обычной загрузки файла пользователем
@app.put("/blocks/{cid}")
async def put_replicated_block(cid, data: bytes = Body(...)):

    try:
        # сохраняем блок
        storage.save_block(cid, data)

    # если содержимое блока не соответствует указанному CID, возвращаем ошибку 400
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    # сообщаем соседней ноде, что блок успешно сохранён
    return {"status": "stored", "cid": cid}

# внутренний endpoint для приёма манифеста от соседней ноды
# используется при репликации, а не для обычного получения файла
@app.put("/manifests/{cid}")
async def put_replicated_manifest(cid, data: bytes = Body(...)):

    try:
        # преобразуем полученные байты в текст JSON, а затем в python-словарь
        manifest = json.loads(data.decode("utf-8"))

        # сохраняем манифест
        storage.save_manifest(cid, manifest)

    # обрабатываем ошибки, если манифест некорректный или его CID не совпадает с содержимым
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Некорректный манифест или CID") from error

    # сообщаем соседней ноде, что манифест успешно сохранён
    return {"status": "stored", "cid": cid}


# endpoint для скачивания целого файла по CID его манифеста
# получает манифест, находит все необходимые блоки и собирает из них исходный файл
@app.get("/files/{cid}")
async def download_file(cid):

    try:
        # получаем манифест локально или скачиваем его у соседней ноды
        manifest = await get_manifest(cid)

        # создаём пустой словарь для хранения полученных блоков
        # ключом будет CID блока, а значением его содержимое в байтах
        blocks = {}

        # запрашиваем все чанки в порядке, записанном в манифесте
        for block_cid in manifest["chunks"]:
            block_response = await get_block(block_cid)

            # сохраняем содержимое полученного блока в словарь
            blocks[block_cid] = block_response.body

        # собираем исходный файл из полученных блоков
        file_data = assemble_file(manifest, blocks)

    # если при получении манифеста или блоков возникла HTTP-ошибка, передаём её дальше
    except HTTPException:
        raise

    # обрабатываем ошибки, которые могут возникнуть при чтении манифеста или сборке файла
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(status_code=500, detail="Не удалось собрать файл") from error

    # возвращаем собранный файл в виде двоичных данных
    return Response(content=file_data, media_type="application/octet-stream")