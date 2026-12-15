FROM python:3.12-slim

# задаём рабочую директорию внутри контейнера
WORKDIR /app

# копируем файлы из requirements.txt в образ Docker.
COPY requirements.txt .
# выполняется установка Python-библиотек во время сборки Docker-образа
RUN pip install --no-cache-dir -r requirements.txt

# копируем исходный код
COPY ipfs_node ./ipfs_node
COPY uploader ./uploader
COPY registry ./registry
