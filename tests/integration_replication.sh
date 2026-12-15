#!/bin/bash

# проверка отказоустойчивости хранилища

set -euo pipefail

# переходим в папку проекта
cd "$(dirname "$0")/.."

# создаём папку для файлов теста
mkdir -p artifacts
rm -f artifacts/generated.txt artifacts/cid.txt
rm -f artifacts/downloaded.txt artifacts/manifest.json

echo "Запускаем сервисы"

docker compose --profile tools up -d --build registry \
postgres-node-1 postgres-node-2 postgres-node-3 \
ipfs-node-1 ipfs-node-2 ipfs-node-3 uploader

echo "Ждём запуска сервисов"

# проверяем, что все сервисы отвечают
for attempt in $(seq 1 60); do
    if curl --silent --fail http://localhost:8004/health >/dev/null \
       && curl --silent --fail http://localhost:8001/health >/dev/null \
       && curl --silent --fail http://localhost:8002/health >/dev/null \
       && curl --silent --fail http://localhost:8005/health >/dev/null \
       && curl --silent --fail http://localhost:8003/health >/dev/null; then
        break
    fi
    sleep 2
done

# проверяем доступность сервисов
curl --silent --fail http://localhost:8004/health >/dev/null
curl --silent --fail http://localhost:8001/health >/dev/null
curl --silent --fail http://localhost:8002/health >/dev/null
curl --silent --fail http://localhost:8005/health >/dev/null
curl --silent --fail http://localhost:8003/health >/dev/null

echo "Проверяем регистрацию нод"

# ждём, пока все три ноды появятся в реестре
for attempt in $(seq 1 30); do
    NODE_COUNT=$(curl --silent --fail http://localhost:8004/nodes \
        | python -c 'import json, sys; print(len(json.load(sys.stdin)["nodes"]))')

    if [ "$NODE_COUNT" -eq 3 ]; then
        break
    fi
    sleep 2
done

if [ "$NODE_COUNT" -ne 3 ]; then
    echo "Не все ноды зарегистрировались"
    exit 1
fi

echo "Все три ноды зарегистрированы"

echo "Загружаем файл через uploader"

curl --silent --show-error --fail \
    -X POST http://localhost:8003/upload

CID="$(cat artifacts/cid.txt)"
echo
echo "CID файла: $CID"

# получаем манифест файла
curl --silent --show-error --fail \
    "http://localhost:8001/manifests/${CID}" \
    --output artifacts/manifest.json

echo "Удаляем данные файла со второй ноды"

# удаляем манифест из базы второй ноды
docker compose exec -T postgres-node-2 \
    psql -U mini_ipfs -d mini_ipfs \
    -c "DELETE FROM manifests WHERE cid = '${CID}';"

# удаляем блоки этого файла из базы второй ноды
python -c '
import json

with open("artifacts/manifest.json", encoding="utf-8") as file:
    manifest = json.load(file)

for block_cid in manifest["chunks"]:
    print(block_cid)
' | while IFS= read -r BLOCK_CID; do
    docker compose exec -T postgres-node-2 \
        psql -U mini_ipfs -d mini_ipfs \
        -c "DELETE FROM blocks WHERE cid = '${BLOCK_CID}';"
done

echo "Останавливаем первую ноду"

docker compose stop ipfs-node-1

echo "Скачиваем файл со второй ноды"

# вторая нода должна получить данные от третьей ноды
curl --silent --show-error --fail \
    "http://localhost:8002/files/${CID}" \
    --output artifacts/downloaded.txt

echo "Сравниваем файлы"

# проверяем, что скачанный файл совпадает с оригиналом
cmp artifacts/generated.txt artifacts/downloaded.txt

echo "Файл успешно восстановлен"

echo "Проверяем, что данные сохранились на второй ноде"

docker compose exec -T postgres-node-2 \
    psql -U mini_ipfs -d mini_ipfs \
    -c "SELECT cid FROM manifests WHERE cid = '${CID}';"

echo "Запускаем первую ноду обратно"

docker compose start ipfs-node-1

# ждём запуска первой ноды
for attempt in $(seq 1 30); do
    if curl --silent --fail http://localhost:8001/health >/dev/null; then
        break
    fi
    sleep 2
done

curl --silent --fail http://localhost:8001/health >/dev/null

echo "Проверяем регистрацию первой ноды"

# после запуска нода должна снова появиться в реестре
for attempt in $(seq 1 30); do
    NODE_COUNT=$(curl --silent --fail http://localhost:8004/nodes \
        | python -c 'import json, sys; print(len(json.load(sys.stdin)["nodes"]))')

    if [ "$NODE_COUNT" -eq 3 ]; then
        break
    fi
    sleep 2
done

if [ "$NODE_COUNT" -ne 3 ]; then
    echo "Первая нода не появилась в реестре"
    exit 1
fi

echo "Первая нода снова зарегистрирована"
echo "Интеграционный тест завершён успешно"
