"""Чтение SceneFileV2 (.sc2).

Порядок данных в файле (SceneFileV2::LoadScene):
    char   signature[4] = "SFV2"
    int32  version
    int32  nodeCount                  — число корневых узлов иерархии
    [version >= 14] versionTags       — KeyedArchive
    [version >= 10] descriptor        — uint32 size, затем size байт
    int32  dataNodeCount
    dataNodeCount раз: DataNode       — KeyedArchive (+ дети по "#childrenCount")
    nodeCount раз: узел иерархии      — KeyedArchive (+ дети по "#childrenCount")

Число детей каждого узла хранится внутри его архива под ключом
"#childrenCount"; дети сериализованы сразу после родителя.

Пороги версий (10, 14) взяты из SceneFileV2.cpp основной ветки
dava.framework — при расхождении с вашим клиентом сверьте его исходники.
"""
from __future__ import annotations

import io
import struct

from .keyedarchive import KAError, KeyedArchive
from .model import SceneFile, SceneNode

MAGIC = b"SFV2"

# С какой версии в файле появились блоки (см. SceneFileV2.cpp).
VERSION_WITH_DESCRIPTOR = 10
VERSION_WITH_TAGS = 14


class SC2Error(ValueError):
    pass


def _read_exact(buf: io.BytesIO, n: int, what: str) -> bytes:
    data = buf.read(n)
    if len(data) != n:
        raise SC2Error(f"обрыв файла при чтении {what}")
    return data


def _read_node(buf: io.BytesIO) -> SceneNode:
    try:
        archive = KeyedArchive.from_stream(buf)
    except KAError as e:
        raise SC2Error(f"ошибка чтения узла: {e}") from e
    node = SceneNode(archive=archive)
    children_count = archive.get("#childrenCount", 0) or 0
    for _ in range(children_count):
        node.children.append(_read_node(buf))
    return node


def read_scene(data: bytes) -> SceneFile:
    buf = io.BytesIO(data)

    if _read_exact(buf, 4, "сигнатуры") != MAGIC:
        raise SC2Error("нет сигнатуры SFV2 — это не .sc2 (файл ещё в .dvpl?)")
    version, node_count = struct.unpack("<ii", _read_exact(buf, 8, "заголовка"))

    scene = SceneFile(version=version, node_count=node_count)

    if version >= VERSION_WITH_TAGS:
        scene.version_tags = KeyedArchive.from_stream(buf)

    if version >= VERSION_WITH_DESCRIPTOR:
        (desc_size,) = struct.unpack(
            "<I", _read_exact(buf, 4, "размера дескриптора")
        )
        scene.descriptor_raw = _read_exact(buf, desc_size, "дескриптора")

    (data_node_count,) = struct.unpack(
        "<i", _read_exact(buf, 4, "числа DataNode")
    )
    for _ in range(data_node_count):
        scene.data_nodes.append(_read_node(buf))

    for _ in range(node_count):
        scene.roots.append(_read_node(buf))

    scene.trailing = buf.read()
    return scene


def read_scene_file(path: str) -> SceneFile:
    """Читает .sc2; если файл обёрнут в .dvpl — сначала распакуйте."""
    with open(path, "rb") as f:
        data = f.read()
    if data[-4:] == b"DVPL":
        from .. import dvpl

        data = dvpl.unpack(data)
    return read_scene(data)
