import os
from datetime import datetime, timezone
from pathlib import Path
import httpx

# получаем адрес IPFS-ноды из переменной окружения
# если переменная не задана, используем адрес первой ноды из Docker Compose
NODE_URL = os.getenv("IPFS_NODE_URL", "http://ipfs-node-1:8000").rstrip("/")
# получаем путь к папке, в которой будут храниться созданные файлы
OUTPUT_DIR = Path(os.getenv("UPLOADER_OUTPUT_DIR", "/artifacts"))

# создаём текстовый файл самостоятельно
def generate_file():
    # получаем текущую дату и время
    created_at = datetime.now(timezone.utc).isoformat()

    # формируем строки, которые будут записаны в файл
    lines = [
        "Файл, созданный сервисом uploader.",
        f"Время создания UTC: {created_at}",
        "Файл будет разбит IPFS-нодой на чанки.",
    ]

    # объединяем строки через перенос строки и преобразуем текст в байты
    return ("\n".join(lines) + "\n").encode("utf-8")

# сохраняем оригинал, загружаем его на ноду и возвращаем CID
def upload_generated_file():
    # создаём папку для файлов, если её ещё нет
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # вызываем функцию генерации файла и получаем его содержимое в байтах
    file_data = generate_file()

    # формируем путь к файлу
    original_path = OUTPUT_DIR / "generated.txt"

    # записываем исходные байты в файл
    original_path.write_bytes(file_data)

    # создаём multipart-запрос с полем file, которое ожидает PUT /files
    response = httpx.put(
        f"{NODE_URL}/files",
        files={"file": (original_path.name, file_data, "text/plain")},
        timeout=30.0,
    )

    # проверяем, что запрос завершился без HTTP-ошибки
    response.raise_for_status()

    # получаем CID из JSON-ответа IPFS-ноды
    cid = response.json()["cid"]

    # сохраняем CID в отдельный файл, чтобы интеграционный скрипт мог его прочитать
    (OUTPUT_DIR / "cid.txt").write_text(cid, encoding="utf-8")

    # возвращаем CID и имя загруженного файла
    return {"cid": cid, "filename": original_path.name}

# позволяет запустить загрузку файла из командной строки
def main():
    # вызываем функцию загрузки файла
    result = upload_generated_file()

    # выводим CID загруженного файла
    print(f"Файл загружен. CID: {result['cid']}")

# проверяем, запущен ли этот файл напрямую, а не импортирован из другого модуля
if __name__ == "__main__":
    main()