import hashlib

from ipfs_node.storage import (
    assemble_file,
    calculate_cid,
    create_manifest,
    split_into_chunks,
)


# проверяем, что функция правильно делит данные на чанки заданного размера
def test_split_into_chunks():
    # создаём тестовые данные из 10 байт
    data = b"abcdefghij"

    # делим данные на чанки по 4 байта
    chunks = split_into_chunks(data, 4)

    # проверяем, что получилось три чанка нужного размера и в правильном порядке
    assert chunks == [b"abcd", b"efgh", b"ij"]

    # проверяем, что после соединения чанков получаются исходные данные
    assert b"".join(chunks) == data


# проверяем, что функция вычисляет правильный CID для переданных байтов
def test_calculate_cid():
    # создаём тестовые данные
    data = b"hello"

    # сравниваем результат нашей функции с результатом hashlib.sha256
    assert calculate_cid(data) == hashlib.sha256(data).hexdigest()


# проверяем, что исходный файл правильно собирается из чанков по данным манифеста
def test_assemble_file_from_manifest():
    # создаём исходные данные, которые будем делить и собирать обратно
    original = b"first-second-third"

    # делим исходные данные на чанки по 6 байт
    chunks = split_into_chunks(original, 6)

    # создаём манифест, в котором хранятся CID чанков и размер исходного файла
    manifest = create_manifest(chunks)

    # создаём словарь, где ключом является CID чанка, а значением его содержимое
    blocks = {calculate_cid(chunk): chunk for chunk in chunks}

    # проверяем, что после сборки получается исходный файл без изменений
    assert assemble_file(manifest, blocks) == original
