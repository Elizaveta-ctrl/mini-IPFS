import httpx
from fastapi import FastAPI, HTTPException

# FastAPI app для хранения адресов IPFS нод
app = FastAPI(title="Mini IPFS Registry")

# общий список адресов, которые зарегистрировали себя в реестре
nodes = []

# добавляет адрес в список
# если адрес уже есть, повторно он не добавляется
@app.post("/nodes")
async def register_node(data: dict):
    if "url" not in data or not isinstance(data["url"], str):
        raise HTTPException(status_code=400, detail="Некорректный адрес ноды")

    # удаляет / в конце адреса, чтобы один и тот же адрес не записывался в разных вариантах
    node_url = data["url"].rstrip("/")

    if node_url not in nodes:
        nodes.append(node_url)

    return {"status": "registered", "url": node_url}

# возвращает весь список зарегистрированных нод
@app.get("/nodes")
async def get_nodes():
    # здесь будут храниться только доступные ноды
    active_nodes = []

    # создаём HTTP-клиент для проверки нод
    async with httpx.AsyncClient(timeout=2.0) as client:
        for node_url in nodes:
            try:
                # проверяем, отвечает ли API ноды
                response = await client.get(f"{node_url}/health")

                # если нода ответила успешно, оставляем её в списке
                response.raise_for_status()
                active_nodes.append(node_url)

            except httpx.HTTPError:
                # если нода недоступна, не добавляем её в новый список
                pass

    # Удаляем из реестра адреса недоступных нод.
    nodes[:] = active_nodes

    return {"nodes": nodes}

# Проверяет, что реестр доступен
@app.get("/health")
async def health():
    return {"status": "ok"}