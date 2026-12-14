"""Запись SceneFileV2 (.sc2) — зеркало reader.py.

Неизменённые KeyedArchive сериализуются из сохранённых сырых байтов,
поэтому прочитанная и сразу записанная сцена совпадает байт в байт.
"""
from __future__ import annotations

import io
import struct

from .keyedarchive import Variant
from .model import SceneFile, SceneNode
from .reader import MAGIC, VERSION_WITH_DESCRIPTOR, VERSION_WITH_TAGS, SC2Error


def _sync_children_count(node: SceneNode) -> None:
    """Обновляет "#childrenCount", если число детей изменилось."""
    stored = node.archive.get("#childrenCount", 0) or 0
    actual = len(node.children)
    if stored != actual:
        node.archive.set("#childrenCount", Variant.int32(actual))


def _write_node(out: io.BytesIO, node: SceneNode) -> None:
    _sync_children_count(node)
    out.write(node.archive.to_bytes())
    for child in node.children:
        _write_node(out, child)


def write_scene(scene: SceneFile) -> bytes:
    out = io.BytesIO()
    out.write(MAGIC)
    out.write(struct.pack("<ii", scene.version, len(scene.roots)))

    if scene.version >= VERSION_WITH_TAGS:
        if scene.version_tags is None:
            raise SC2Error(
                f"версия {scene.version} требует блок versionTags"
            )
        out.write(scene.version_tags.to_bytes())

    if scene.version >= VERSION_WITH_DESCRIPTOR:
        if scene.descriptor_raw is None:
            raise SC2Error(f"версия {scene.version} требует дескриптор")
        out.write(struct.pack("<I", len(scene.descriptor_raw)))
        out.write(scene.descriptor_raw)

    out.write(struct.pack("<i", len(scene.data_nodes)))
    for dn in scene.data_nodes:
        _write_node(out, dn)

    for root in scene.roots:
        _write_node(out, root)

    out.write(scene.trailing)
    return out.getvalue()


def write_scene_file(path: str, scene: SceneFile, as_dvpl: bool = False) -> None:
    data = write_scene(scene)
    if as_dvpl:
        from .. import dvpl

        data = dvpl.pack(data)
    with open(path, "wb") as f:
        f.write(data)
