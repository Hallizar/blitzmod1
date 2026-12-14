"""Командная строка blitzmod.

Примеры:
    python -m blitzmod dvpl unpack tank.sc2.dvpl
    python -m blitzmod dvpl pack tank.sc2
    python -m blitzmod dvpl roundtrip tank.sc2.dvpl
    python -m blitzmod sc2 dump tank.sc2
    python -m blitzmod sc2 roundtrip tank.sc2
    python -m blitzmod add-part tank.sc2 part.glb --donor Gun --parent Turret --name MyPart
"""
from __future__ import annotations

import argparse
import sys

from . import dvpl
from .sc2 import read_scene_file, write_scene, write_scene_file
from .sc2.keyedarchive import TYPE_BYTE_ARRAY, TYPE_KEYED_ARCHIVE, TYPE_NAMES
from .sc2.model import SceneFile, SceneNode, describe_vertex_format


# ---------- dvpl ----------

def cmd_dvpl_unpack(args) -> int:
    out = dvpl.unpack_file(args.input, args.output)
    print(f"распаковано: {out}")
    return 0


def cmd_dvpl_pack(args) -> int:
    out = dvpl.pack_file(args.input, args.output, compress=not args.no_compress)
    print(f"упаковано: {out}")
    return 0


def cmd_dvpl_roundtrip(args) -> int:
    with open(args.input, "rb") as f:
        original = f.read()
    data = dvpl.unpack(original)
    repacked = dvpl.pack(data)
    if repacked == original:
        print("OK: распаковка+упаковка дала байт в байт тот же файл")
        return 0
    # Разный уровень/версия LZ4 может дать другое сжатие — это не ошибка
    # формата: проверяем, что распаковка повторной упаковки совпадает.
    if dvpl.unpack(repacked) == data:
        print(
            "OK: данные совпадают; сжатый поток отличается "
            "(другая реализация LZ4) — это нормально, клиент проверяет CRC "
            "самого тела, а не исходного файла"
        )
        return 0
    print("FAIL: данные после round-trip не совпали")
    return 1


# ---------- sc2 ----------

def _node_summary(node: SceneNode) -> str:
    parts = [node.class_name]
    if node.name:
        parts.append(f"'{node.name}'")
    nid = node.node_id
    if nid is not None:
        parts.append(f"id={nid}")
    if node.class_name == "PolygonGroup":
        vf = node.archive.get("vertexFormat", 0)
        vc = node.archive.get("vertexCount", 0)
        ic = node.archive.get("indexCount", 0)
        verts = node.archive.get("vertices", b"")
        parts.append(
            f"[{describe_vertex_format(vf)}] verts={vc} idx={ic}"
        )
        if vc:
            if len(verts) % vc == 0:
                parts.append(f"stride={len(verts) // vc}")
            else:
                parts.append(
                    f"!!! size {len(verts)} не кратен vertexCount {vc}"
                )
    return " ".join(parts)


def _dump_node(node: SceneNode, depth: int, keys: bool) -> None:
    print("  " * depth + "- " + _node_summary(node))
    if keys:
        for key, var in node.archive.items.items():
            tname = TYPE_NAMES.get(var.type, f"?{var.type}")
            if var.type == TYPE_BYTE_ARRAY:
                val = f"<{len(var.value)} bytes>"
            elif var.type == TYPE_KEYED_ARCHIVE:
                val = f"<archive, {len(var.value)} keys>"
            else:
                val = repr(var.value)
                if len(val) > 100:
                    val = val[:100] + "..."
            print("  " * depth + f"    {key} ({tname}) = {val}")
    for child in node.children:
        _dump_node(child, depth + 1, keys)


def cmd_sc2_dump(args) -> int:
    scene = read_scene_file(args.input)
    print(f"SceneFileV2 версия {scene.version}, корневых узлов: {scene.node_count}")
    if scene.version_tags is not None:
        tags = {k: scene.version_tags.get(k) for k in scene.version_tags}
        print(f"versionTags: {tags}")
    if scene.descriptor_raw is not None:
        print(f"descriptor: {len(scene.descriptor_raw)} байт")
    print(f"\nDataNodes ({len(scene.data_nodes)}):")
    for dn in scene.data_nodes:
        _dump_node(dn, 1, args.keys)
    print("\nИерархия:")
    for root in scene.roots:
        _dump_node(root, 1, args.keys)
    if scene.trailing:
        print(f"\n!!! после иерархии остались байты: {len(scene.trailing)}")
    return 0


def cmd_sc2_roundtrip(args) -> int:
    with open(args.input, "rb") as f:
        original = f.read()
    was_dvpl = original[-4:] == b"DVPL"
    data = dvpl.unpack(original) if was_dvpl else original
    from .sc2.reader import read_scene

    scene = read_scene(data)
    rewritten = write_scene(scene)
    if rewritten == data:
        print(
            f"OK: сцена (v{scene.version}, {len(scene.data_nodes)} DataNode, "
            f"{len(scene.roots)} корней) переписана байт в байт"
        )
        return 0
    print(f"FAIL: размер исходника {len(data)}, после записи {len(rewritten)}")
    for i, (a, b) in enumerate(zip(data, rewritten)):
        if a != b:
            print(f"первое расхождение на смещении {i} (0x{i:x})")
            break
    return 1


# ---------- add-part ----------

def cmd_add_part(args) -> int:
    from .addpart import add_part_clone
    from .gltf_io import load_glb

    scene = read_scene_file(args.scene)
    meshes = load_glb(args.glb)
    if len(meshes) > 1:
        print(f"в GLB {len(meshes)} примитивов, берётся первый: '{meshes[0].name}'")
    node = add_part_clone(
        scene, args.donor, args.parent, meshes[0], args.name
    )
    out = args.output or args.scene
    write_scene_file(out, scene, as_dvpl=out.lower().endswith(".dvpl"))
    print(f"узел '{node.name}' добавлен под '{args.parent}', записано: {out}")
    print("ЭКСПЕРИМЕНТАЛЬНО: проверьте результат в игре/ResourceEditor")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="blitzmod", description="Инструменты модификации ресурсов WoT Blitz"
    )
    sub = p.add_subparsers(dest="command", required=True)

    pd = sub.add_parser("dvpl", help="работа с контейнерами .dvpl")
    dsub = pd.add_subparsers(dest="dvpl_command", required=True)
    x = dsub.add_parser("unpack", help="распаковать .dvpl")
    x.add_argument("input")
    x.add_argument("output", nargs="?")
    x.set_defaults(func=cmd_dvpl_unpack)
    x = dsub.add_parser("pack", help="упаковать в .dvpl")
    x.add_argument("input")
    x.add_argument("output", nargs="?")
    x.add_argument("--no-compress", action="store_true")
    x.set_defaults(func=cmd_dvpl_pack)
    x = dsub.add_parser("roundtrip", help="проверить распаковку+упаковку")
    x.add_argument("input")
    x.set_defaults(func=cmd_dvpl_roundtrip)

    ps = sub.add_parser("sc2", help="работа со сценами .sc2")
    ssub = ps.add_subparsers(dest="sc2_command", required=True)
    x = ssub.add_parser("dump", help="показать дерево сцены")
    x.add_argument("input")
    x.add_argument("--keys", action="store_true", help="печатать все ключи архивов")
    x.set_defaults(func=cmd_sc2_dump)
    x = ssub.add_parser("roundtrip", help="проверить чтение+запись байт в байт")
    x.add_argument("input")
    x.set_defaults(func=cmd_sc2_roundtrip)

    x = sub.add_parser("add-part", help="добавить деталь из GLB (экспериментально)")
    x.add_argument("scene", help="файл .sc2 (или .sc2.dvpl)")
    x.add_argument("glb", help="деталь в формате GLB")
    x.add_argument("--donor", required=True, help="имя узла-донора (копируем материал)")
    x.add_argument("--parent", required=True, help="имя узла-родителя (напр. башня)")
    x.add_argument("--name", required=True, help="имя нового узла")
    x.add_argument("--output", help="куда писать (по умолчанию поверх scene)")
    x.set_defaults(func=cmd_add_part)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as e:  # noqa: BLE001 — CLI показывает ошибку человеку
        print(f"ошибка: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
