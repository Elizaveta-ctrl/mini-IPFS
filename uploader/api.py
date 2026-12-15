# HTTP API сервиса uploader с автоматически создаваемым Swagger UI
from fastapi import FastAPI, HTTPException
import httpx
from uploader.main import upload_generated_file

# Создаём приложение FastAPI и задаём название и описание для Swagger
app = FastAPI(
    title="Mini IPFS Uploader",
    description="Создание файла и загрузка в IPFS"
)

@app.get("/health") # Проверяем, доступен ли сервис uploader
async def health():
    return {"status": "ok"} # Возвращаем ответ, что сервис работает

@app.post("/upload") # Создаём новый файл и отправляем его на первую IPFS-ноду
async def upload():
    try: # Вызываем функцию, которая создаёт файл и загружает его на ноду
        return upload_generated_file()

    # Если при отправке файла возникла HTTP-ошибка
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=502,
            detail="Не удалось загрузить файл в IPFS-ноду"
        ) from error