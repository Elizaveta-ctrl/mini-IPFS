import hashlib
import json
import psycopg # библиотека Python для работы с PostgreSQL

# Размер одного чанка 256 КиБ
DEFAULT_CHUNK_SIZE = 256 * 1024


def calculate_cid(data):
    # Возвращает CID в виде hex-представления SHA-256 содержимого
    # hashlib.sha256(data) вычисляет хеш SHA-256 от переданных данных (байтовый тип данных)
    # .hexdigest() превращает результат в строку из шестнадцатеричных символов
    return hashlib.sha256(data).hexdigest()


def split_into_chunks(data, chunk_size=DEFAULT_CHUNK_SIZE):
    # Делит байты на чанки заданного размера, сохраняя исходный порядок
    if chunk_size <= 0:
        raise ValueError("Размер чанка должен быть положительным")

    # Пустой файл представляется пустым списком чанков
    return [data[index:index + chunk_size] for index in range(0, len(data), chunk_size)]


def create_manifest(chunks):
    # Создаёт манифест со списком CID чанков в исходном порядке
    return {
        "chunks": [calculate_cid(chunk) for chunk in chunks],
        "size": sum(len(chunk) for chunk in chunks),
    }


def serialize_manifest(manifest):
    # Сериализует манифест в однозначный JSON для стабильного хэширования.
    # тк манифест изначально это python-словарь, для записи на диск нужно преобразовать его в JSON, а потом в байты
    # json.dumps() превращает python-словарь в строку JSON
    return json.dumps(
        manifest,
        ensure_ascii=False, # Разрешает сохранять обычные символы, не входящие в ASCII, иначе была бы замена на спец. послед-ти
        sort_keys=True, # Сортирует ключи словаря тк важно получать одинаковое представление манифеста при одинаковых данных
        separators=(",", ":"), # Убирает лишние пробелы между элементами JSON
    ).encode("utf-8") # .encode("utf-8") превращает строку в байты в кодировке UTF-8
# тк функция calculate_cid() принимает bytes


def assemble_file(manifest, blocks):
    # Два аргумента: манифест, содержащий порядок блоков и размер исходного файла
    # и словарь с содержимым блоков, где ключ - CID, а значение - байты блока
    # Собирает файл из блоков согласно порядку CID в манифесте.

    result = b"".join(blocks[cid] for cid in manifest["chunks"])
    # manifest["chunks"] это список CID в нужном порядке
    # blocks[cid] - обращение к словарю по ключу для получения содержимого соответствующего блока
    # b"".join() соединяет последовательность байтов в одну последовательность без добавления разделителей
    return result


class PostgresStorage:
    # Хранит блоки и манифесты в PostgreSQL

    def __init__(self, database_url):
        self.database_url = database_url
        self.create_tables()

    def create_tables(self):
        # создаём таблицы, если их ещё нет
        # connect() устанавливает соединение с бд
        # self.database_url - адрес подключения к бд
        with psycopg.connect(self.database_url) as connection:
            # connection.execute() отправляет SQL команду в постгрес
            connection.execute("""
                CREATE TABLE IF NOT EXISTS blocks (
                    cid TEXT PRIMARY KEY,
                    data BYTEA NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS manifests (
                    cid TEXT PRIMARY KEY,
                    data BYTEA NOT NULL
                )
            """)

    def save_block(self, cid, data):
        # сохраняем блок после проверки его CID
        if calculate_cid(data) != cid:
            raise ValueError("CID блока не соответствует его содержимому")

        with psycopg.connect(self.database_url) as connection:
            connection.execute(
                """
                INSERT INTO blocks (cid, data)
                VALUES (%s, %s)
                ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data
                """,
                (cid, data),
            )

    def get_block(self, cid):
        # Возвращаем блок из базы, а если его нет - None
        with psycopg.connect(self.database_url) as connection:
            row = connection.execute(
                "SELECT data FROM blocks WHERE cid = %s",
                (cid,),
            ).fetchone()

        return bytes(row[0]) if row is not None else None

    def save_manifest(self, cid, manifest):
        # Сохраняем манифест после проверки его CID
        data = serialize_manifest(manifest)
        if calculate_cid(data) != cid:
            raise ValueError("CID манифеста не соответствует его содержимому")

        with psycopg.connect(self.database_url) as connection:
            connection.execute(
                """
                INSERT INTO manifests (cid, data)
                VALUES (%s, %s)
                ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data
                """,
                (cid, data),
            )

    def get_manifest(self, cid):
        # Читаем манифест из базы и проверяем его CID
        with psycopg.connect(self.database_url) as connection:
            row = connection.execute(
                "SELECT data FROM manifests WHERE cid = %s",
                (cid,),
            ).fetchone()

        if row is None:
            return None

        data = bytes(row[0])
        if calculate_cid(data) != cid:
            raise ValueError("Сохранённый манифест повреждён")

        return json.loads(data.decode("utf-8"))
