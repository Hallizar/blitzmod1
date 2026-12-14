"""Модель сцены SceneFileV2 и форматы вершин PolygonGroup.

Источник истины: dava.framework
    Sources/Internal/Scene3D/SceneFileV2.cpp
    Sources/Internal/Render/3D/PolygonGroup.cpp
    Sources/Internal/Render/RenderBase.h (флаги EVF_*)

ВНИМАНИЕ: размеры атрибутов (особенно PIVOT/JOINT*) менялись между
ревизиями DAVA. Прежде чем паковать геометрию, сверьте stride:
len(vertices) должен делиться на vertex_count у реальных PolygonGroup
вашего клиента — команда `sc2 dump` это проверяет и печатает.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntFlag

from .keyedarchive import KeyedArchive, Variant


class VertexFormat(IntFlag):
    """Флаги вершинного формата DAVA (EVF_*)."""

    VERTEX = 1
    NORMAL = 1 << 1
    COLOR = 1 << 2
    TEXCOORD0 = 1 << 3
    TEXCOORD1 = 1 << 4
    TEXCOORD2 = 1 << 5
    TEXCOORD3 = 1 << 6
    TANGENT = 1 << 7
    BINORMAL = 1 << 8
    HARD_JOINTINDEX = 1 << 9
    PIVOT4 = 1 << 10
    FLEXIBILITY = 1 << 11
    ANGLE_SIN_COS = 1 << 12
    JOINTINDEX = 1 << 13
    JOINTWEIGHT = 1 << 14
    CUBETEXCOORD0 = 1 << 15
    CUBETEXCOORD1 = 1 << 16
    CUBETEXCOORD2 = 1 << 17
    CUBETEXCOORD3 = 1 << 18


# Размер каждого атрибута в байтах (GetVertexSize в RenderBase.cpp).
ATTRIBUTE_SIZES: dict[VertexFormat, int] = {
    VertexFormat.VERTEX: 12,
    VertexFormat.NORMAL: 12,
    VertexFormat.COLOR: 4,
    VertexFormat.TEXCOORD0: 8,
    VertexFormat.TEXCOORD1: 8,
    VertexFormat.TEXCOORD2: 8,
    VertexFormat.TEXCOORD3: 8,
    VertexFormat.TANGENT: 12,
    VertexFormat.BINORMAL: 12,
    VertexFormat.HARD_JOINTINDEX: 4,
    VertexFormat.PIVOT4: 16,
    VertexFormat.FLEXIBILITY: 4,
    VertexFormat.ANGLE_SIN_COS: 8,
    VertexFormat.JOINTINDEX: 4,
    VertexFormat.JOINTWEIGHT: 4,
    VertexFormat.CUBETEXCOORD0: 12,
    VertexFormat.CUBETEXCOORD1: 12,
    VertexFormat.CUBETEXCOORD2: 12,
    VertexFormat.CUBETEXCOORD3: 12,
}


def vertex_stride(fmt: int) -> int:
    """Размер одной вершины в байтах для данного набора флагов."""
    stride = 0
    for flag, size in ATTRIBUTE_SIZES.items():
        if fmt & flag:
            stride += size
    unknown = fmt & ~sum(ATTRIBUTE_SIZES)
    if unknown:
        raise ValueError(f"неизвестные флаги вершинного формата: {unknown:#x}")
    return stride


def describe_vertex_format(fmt: int) -> str:
    names = [f.name for f in VertexFormat if fmt & f]
    return "|".join(names) if names else "0"


@dataclass
class SceneNode:
    """Узел иерархии (или DataNode) — KeyedArchive плюс дети."""

    archive: KeyedArchive
    children: list["SceneNode"] = field(default_factory=list)

    @property
    def class_name(self) -> str:
        return self.archive.get("##name", "?")

    @property
    def name(self) -> str:
        return self.archive.get("name", "")

    @property
    def node_id(self):
        return self.archive.get("#id")

    def walk(self):
        """Обход в глубину: (узел, глубина)."""
        stack = [(self, 0)]
        while stack:
            node, depth = stack.pop()
            yield node, depth
            for child in reversed(node.children):
                stack.append((child, depth + 1))

    def find(self, name: str) -> "SceneNode | None":
        """Ищет узел по имени (поле 'name') среди себя и потомков."""
        for node, _ in self.walk():
            if node.name == name:
                return node
        return None


@dataclass
class SceneFile:
    """Разобранный .sc2."""

    version: int
    node_count: int  # количество корневых узлов из заголовка
    version_tags: KeyedArchive | None = None
    descriptor_raw: bytes | None = None  # блок дескриптора как есть
    data_nodes: list[SceneNode] = field(default_factory=list)
    roots: list[SceneNode] = field(default_factory=list)
    trailing: bytes = b""  # байты после последнего узла, если есть

    def find_node(self, name: str) -> SceneNode | None:
        for root in self.roots:
            found = root.find(name)
            if found is not None:
                return found
        return None

    def polygon_groups(self) -> list[SceneNode]:
        return [
            n for n in self.data_nodes if n.class_name == "PolygonGroup"
        ]

    def max_data_node_id(self) -> int:
        best = 0
        for n in self.data_nodes:
            nid = n.node_id
            if isinstance(nid, int) and nid > best:
                best = nid
        return best


# Примитивы DAVA: PRIMITIVETYPE_TRIANGLELIST = 1
PRIMITIVE_TRIANGLELIST = 1
# Форматы индексов: EIF_16 = 0, EIF_32 = 1
INDEX_FORMAT_16 = 0
INDEX_FORMAT_32 = 1


def build_polygon_group_archive(
    pg_id: int,
    vertex_format: int,
    vertex_count: int,
    vertices: bytes,
    indices: bytes,
    index_format: int = INDEX_FORMAT_16,
    texture_coord_count: int = 1,
    cube_texture_coord_count: int = 0,
) -> KeyedArchive:
    """Собирает KeyedArchive DataNode'а PolygonGroup (PolygonGroup::Save)."""
    stride = vertex_stride(vertex_format)
    if len(vertices) != vertex_count * stride:
        raise ValueError(
            f"размер буфера вершин {len(vertices)} != "
            f"{vertex_count} * stride {stride}"
        )
    index_size = 2 if index_format == INDEX_FORMAT_16 else 4
    if len(indices) % index_size:
        raise ValueError("размер буфера индексов не кратен размеру индекса")
    arc = KeyedArchive()
    arc.set("##name", Variant.string("PolygonGroup"))
    arc.set("#id", Variant.uint64(pg_id))
    arc.set("vertexFormat", Variant.int32(vertex_format))
    arc.set("vertexCount", Variant.int32(vertex_count))
    arc.set("indexCount", Variant.int32(len(indices) // index_size))
    arc.set("indexFormat", Variant.int32(index_format))
    arc.set("textureCoordCount", Variant.int32(texture_coord_count))
    arc.set("cubeTextureCoordCount", Variant.int32(cube_texture_coord_count))
    arc.set("packing", Variant.int32(0))  # PACKING_NONE
    arc.set("primitiveType", Variant.int32(PRIMITIVE_TRIANGLELIST))
    arc.set("rhi_primitiveType", Variant.int32(PRIMITIVE_TRIANGLELIST))
    arc.set("vertices", Variant.byte_array(vertices))
    arc.set("indices", Variant.byte_array(indices))
    return arc
