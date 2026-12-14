"""Добавление детали в сцену (ЭКСПЕРИМЕНТАЛЬНО).

Надёжный путь — клонирование: берём существующий узел-деталь (донор),
копируем его архив целиком (материал, компоненты, флаги остаются теми
же), подменяем геометрию на новую и переименовываем. Так не нужно
угадывать точные ключи сериализации RenderComponent вашей версии DAVA.

Порядок работы:
  1. `python -m blitzmod sc2 dump tank.sc2` — найдите подходящий узел-донор
     (небольшая деталь с одним RenderBatch) и узел-родитель (напр. башню).
  2. add_part_clone(...) — клонирует донора, создаёт новый PolygonGroup из
     GLB и перевешивает ссылки на него.

Ссылка на геометрию ищется автоматически: в архиве донора (рекурсивно)
находятся uint64-значения, равные #id какого-либо PolygonGroup, и
заменяются на id нового. Если у донора несколько батчей — возьмите
донора попроще.
"""
from __future__ import annotations

from .gltf_io import MeshData, mesh_to_polygon_group
from .sc2.keyedarchive import TYPE_KEYED_ARCHIVE, TYPE_UINT64, KeyedArchive, Variant
from .sc2.model import SceneFile, SceneNode


class AddPartError(RuntimeError):
    pass


def _replace_uint64(arc: KeyedArchive, old: int, new: int) -> int:
    """Рекурсивно заменяет uint64-значения old -> new. Возвращает число замен."""
    count = 0
    for key, var in list(arc.items.items()):
        if var.type == TYPE_UINT64 and var.value == old:
            arc.set(key, Variant.uint64(new))
            count += 1
        elif var.type == TYPE_KEYED_ARCHIVE:
            count += _replace_uint64(var.value, old, new)
    return count


def _collect_uint64(arc: KeyedArchive, out: set[int]) -> None:
    for var in arc.items.values():
        if var.type == TYPE_UINT64:
            out.add(var.value)
        elif var.type == TYPE_KEYED_ARCHIVE:
            _collect_uint64(var.value, out)


def donor_polygon_group_ids(scene: SceneFile, donor: SceneNode) -> list[int]:
    """Какие PolygonGroup #id упоминает узел-донор."""
    mentioned: set[int] = set()
    _collect_uint64(donor.archive, mentioned)
    pg_ids = {
        n.node_id for n in scene.polygon_groups() if isinstance(n.node_id, int)
    }
    return sorted(mentioned & pg_ids)


def add_part_clone(
    scene: SceneFile,
    donor_name: str,
    parent_name: str,
    mesh: MeshData,
    new_name: str,
) -> SceneNode:
    """Клонирует узел-донор и подменяет его геометрию на mesh.

    Возвращает добавленный узел. Сцену после этого нужно записать writer'ом.
    """
    donor = scene.find_node(donor_name)
    if donor is None:
        raise AddPartError(f"узел-донор '{donor_name}' не найден")
    if donor.children:
        raise AddPartError(
            "у донора есть дочерние узлы — возьмите простую деталь без детей"
        )
    parent = scene.find_node(parent_name)
    if parent is None:
        raise AddPartError(f"узел-родитель '{parent_name}' не найден")

    pg_ids = donor_polygon_group_ids(scene, donor)
    if len(pg_ids) != 1:
        raise AddPartError(
            f"у донора найдено {len(pg_ids)} ссылок на PolygonGroup "
            f"({pg_ids}); нужен донор ровно с одной геометрией"
        )
    old_pg_id = pg_ids[0]

    # Новая геометрия: формат вершин берём как у донора, если упаковщик
    # его поддерживает, иначе VERTEX|NORMAL|TEXCOORD0.
    new_pg_id = scene.max_data_node_id() + 1
    donor_pg = next(
        n for n in scene.polygon_groups() if n.node_id == old_pg_id
    )
    donor_format = donor_pg.archive.get("vertexFormat", 0)
    try:
        pg_archive = mesh_to_polygon_group(mesh, new_pg_id, donor_format)
    except ValueError:
        pg_archive = mesh_to_polygon_group(mesh, new_pg_id, None)
    scene.data_nodes.append(SceneNode(archive=pg_archive))

    clone = SceneNode(archive=donor.archive.clone())
    clone.archive.set("name", Variant.string(new_name))
    replaced = _replace_uint64(clone.archive, old_pg_id, new_pg_id)
    if replaced == 0:
        raise AddPartError("не удалось перевесить ссылку на геометрию")
    # Новый id сущности, чтобы не конфликтовать с донором (если ключ есть).
    if "#id" in clone.archive:
        clone.archive.set(
            "#id", Variant.uint64(scene.max_data_node_id() + 2)
        )

    parent.children.append(clone)
    return clone
