"""Импорт геометрии из glTF/GLB (экспорт из Blender) в буферы PolygonGroup.

Деталь экспортируйте из Blender так:
    - применить все трансформы (Ctrl+A -> All Transforms);
    - +Y up (стандарт glTF; ось при необходимости поправите трансформом узла);
    - формат GLB, с нормалями и UV.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np
from pygltflib import GLTF2

from .sc2.model import (
    INDEX_FORMAT_16,
    INDEX_FORMAT_32,
    VertexFormat,
    build_polygon_group_archive,
    vertex_stride,
)

_COMPONENT_DTYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
_TYPE_COUNTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


@dataclass
class MeshData:
    positions: np.ndarray  # (N, 3) float32
    normals: np.ndarray | None  # (N, 3) float32
    uvs: np.ndarray | None  # (N, 2) float32
    indices: np.ndarray  # (M,) uint32, тройки = треугольники
    name: str = ""


def _read_accessor(gltf: GLTF2, accessor_index: int) -> np.ndarray:
    acc = gltf.accessors[accessor_index]
    if acc.bufferView is None:
        raise ValueError("accessor без bufferView (sparse не поддержан)")
    view = gltf.bufferViews[acc.bufferView]
    blob = gltf.binary_blob()
    dtype = np.dtype(_COMPONENT_DTYPES[acc.componentType]).newbyteorder("<")
    ncomp = _TYPE_COUNTS[acc.type]
    item_size = dtype.itemsize * ncomp
    stride = view.byteStride or item_size
    start = (view.byteOffset or 0) + (acc.byteOffset or 0)
    raw = blob[start : start + stride * (acc.count - 1) + item_size]
    arr = np.lib.stride_tricks.as_strided(
        np.frombuffer(raw, dtype=np.uint8),
        shape=(acc.count, item_size),
        strides=(stride, 1),
    ).copy()
    return arr.view(dtype).reshape(acc.count, ncomp)


def load_glb(path: str) -> list[MeshData]:
    """Загружает все примитивы всех мешей GLB (трансформы узлов не применяются)."""
    gltf = GLTF2().load(path)
    meshes: list[MeshData] = []
    for mesh in gltf.meshes or []:
        for prim in mesh.primitives:
            if prim.mode not in (None, 4):  # 4 = TRIANGLES
                raise ValueError(
                    f"примитив '{mesh.name}' не из треугольников (mode={prim.mode})"
                )
            attrs = prim.attributes
            if attrs.POSITION is None:
                raise ValueError(f"у примитива '{mesh.name}' нет POSITION")
            positions = _read_accessor(gltf, attrs.POSITION).astype(np.float32)
            normals = (
                _read_accessor(gltf, attrs.NORMAL).astype(np.float32)
                if attrs.NORMAL is not None
                else None
            )
            uvs = (
                _read_accessor(gltf, attrs.TEXCOORD_0).astype(np.float32)
                if attrs.TEXCOORD_0 is not None
                else None
            )
            if prim.indices is not None:
                indices = _read_accessor(gltf, prim.indices).reshape(-1)
            else:
                indices = np.arange(len(positions), dtype=np.uint32)
            meshes.append(
                MeshData(
                    positions=positions,
                    normals=normals,
                    uvs=uvs,
                    indices=indices.astype(np.uint32),
                    name=mesh.name or "",
                )
            )
    if not meshes:
        raise ValueError("в GLB нет мешей")
    return meshes


def pack_vertices(mesh: MeshData, vertex_format: int) -> bytes:
    """Интерливит атрибуты меша в вершинный буфер DAVA заданного формата.

    Поддержаны VERTEX | NORMAL | TEXCOORD0. Если формат требует атрибут,
    которого нет в меше, будет ошибка.
    """
    supported = (
        VertexFormat.VERTEX | VertexFormat.NORMAL | VertexFormat.TEXCOORD0
    )
    if vertex_format & ~supported:
        raise ValueError(
            "pack_vertices поддерживает только VERTEX|NORMAL|TEXCOORD0; "
            "для других форматов расширьте функцию "
            f"(запрошено: {vertex_format:#x})"
        )
    n = len(mesh.positions)
    columns: list[np.ndarray] = []
    if vertex_format & VertexFormat.VERTEX:
        columns.append(mesh.positions)
    if vertex_format & VertexFormat.NORMAL:
        if mesh.normals is None:
            raise ValueError("формат требует нормали, а в меше их нет")
        columns.append(mesh.normals)
    if vertex_format & VertexFormat.TEXCOORD0:
        if mesh.uvs is None:
            raise ValueError("формат требует UV, а в меше их нет")
        columns.append(mesh.uvs)
    inter = np.hstack(columns).astype("<f4")
    data = inter.tobytes()
    assert len(data) == n * vertex_stride(vertex_format)
    return data


def mesh_to_polygon_group(mesh: MeshData, pg_id: int, vertex_format: int | None = None):
    """Строит KeyedArchive PolygonGroup из меша glTF."""
    if vertex_format is None:
        vertex_format = int(VertexFormat.VERTEX)
        if mesh.normals is not None:
            vertex_format |= VertexFormat.NORMAL
        if mesh.uvs is not None:
            vertex_format |= VertexFormat.TEXCOORD0
    vertices = pack_vertices(mesh, vertex_format)
    if len(mesh.positions) <= 0xFFFF:
        indices = mesh.indices.astype("<u2").tobytes()
        index_format = INDEX_FORMAT_16
    else:
        indices = mesh.indices.astype("<u4").tobytes()
        index_format = INDEX_FORMAT_32
    tex_count = 1 if vertex_format & VertexFormat.TEXCOORD0 else 0
    return build_polygon_group_archive(
        pg_id=pg_id,
        vertex_format=vertex_format,
        vertex_count=len(mesh.positions),
        vertices=vertices,
        indices=indices,
        index_format=index_format,
        texture_coord_count=tex_count,
    )
