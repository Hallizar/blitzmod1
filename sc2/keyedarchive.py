"""KeyedArchive и VariantType — контейнер свойств DAVA Engine.

Источник истины: dava.framework
    Sources/Internal/FileSystem/KeyedArchive.cpp
    Sources/Internal/FileSystem/VariantType.cpp

Формат KeyedArchive (версия 1):
    char   magic[2] = "KA"
    uint16 version  = 1
    uint32 count
    count раз: ключ (VariantType STRING), значение (VariantType)

VariantType: 1 байт типа, затем данные (строки и массивы с префиксом
int32-длины, числа/векторы фиксированного размера, всё little-endian).

Ключевой принцип инструмента: каждый распарсенный архив помнит свои
исходные байты (`raw`). Пока архив не менялся, сериализация возвращает
их без изменений — это гарантирует round-trip байт в байт.

ВНИМАНИЕ: реализована версия 1 (её пишет KeyedArchive::Save в DAVA).
Если в файлах вашего клиента встретится другая версия KA, парсер
упадёт с понятной ошибкой — тогда формат нужно досмотреть в исходниках
DAVA той ревизии, на которой собран клиент.
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from typing import Any, Iterator

# --- Типы VariantType (Sources/Internal/FileSystem/VariantType.h) ---
TYPE_NONE = 0
TYPE_BOOLEAN = 1
TYPE_INT32 = 2
TYPE_FLOAT = 3
TYPE_STRING = 4
TYPE_WIDE_STRING = 5
TYPE_BYTE_ARRAY = 6
TYPE_UINT32 = 7
TYPE_KEYED_ARCHIVE = 8
TYPE_INT64 = 9
TYPE_UINT64 = 10
TYPE_VECTOR2 = 11
TYPE_VECTOR3 = 12
TYPE_VECTOR4 = 13
TYPE_MATRIX2 = 14
TYPE_MATRIX3 = 15
TYPE_MATRIX4 = 16
TYPE_COLOR = 17
TYPE_FASTNAME = 18
TYPE_AABBOX3 = 19
TYPE_FILEPATH = 20
TYPE_FLOAT64 = 21
TYPE_INT8 = 22
TYPE_UINT8 = 23
TYPE_INT16 = 24
TYPE_UINT16 = 25

TYPE_NAMES = {
    TYPE_NONE: "none",
    TYPE_BOOLEAN: "bool",
    TYPE_INT32: "int32",
    TYPE_FLOAT: "float",
    TYPE_STRING: "string",
    TYPE_WIDE_STRING: "wstring",
    TYPE_BYTE_ARRAY: "bytes",
    TYPE_UINT32: "uint32",
    TYPE_KEYED_ARCHIVE: "archive",
    TYPE_INT64: "int64",
    TYPE_UINT64: "uint64",
    TYPE_VECTOR2: "vec2",
    TYPE_VECTOR3: "vec3",
    TYPE_VECTOR4: "vec4",
    TYPE_MATRIX2: "mat2",
    TYPE_MATRIX3: "mat3",
    TYPE_MATRIX4: "mat4",
    TYPE_COLOR: "color",
    TYPE_FASTNAME: "fastname",
    TYPE_AABBOX3: "aabbox3",
    TYPE_FILEPATH: "filepath",
    TYPE_FLOAT64: "float64",
    TYPE_INT8: "int8",
    TYPE_UINT8: "uint8",
    TYPE_INT16: "int16",
    TYPE_UINT16: "uint16",
}

# Количество float в векторных типах.
_FLOAT_COUNTS = {
    TYPE_VECTOR2: 2,
    TYPE_VECTOR3: 3,
    TYPE_VECTOR4: 4,
    TYPE_MATRIX2: 4,
    TYPE_MATRIX3: 9,
    TYPE_MATRIX4: 16,
    TYPE_COLOR: 4,
    TYPE_AABBOX3: 6,
}

_SCALARS = {
    TYPE_INT32: "<i",
    TYPE_UINT32: "<I",
    TYPE_FLOAT: "<f",
    TYPE_INT64: "<q",
    TYPE_UINT64: "<Q",
    TYPE_FLOAT64: "<d",
    TYPE_INT8: "<b",
    TYPE_UINT8: "<B",
    TYPE_INT16: "<h",
    TYPE_UINT16: "<H",
}

_STRING_TYPES = (TYPE_STRING, TYPE_FASTNAME, TYPE_FILEPATH)

# Размер wchar_t в сборке, которой сохранялись ассеты (Win = 2, Mac/Linux = 4).
# В .sc2 WIDE_STRING практически не встречается; при необходимости поменяйте.
WCHAR_SIZE = 4
_WCHAR_ENC = {2: "utf-16-le", 4: "utf-32-le"}

STRING_ENCODING = "utf-8"
# surrogateescape — чтобы не-UTF8 байты (напр. cp1251) пережили round-trip.
STRING_ERRORS = "surrogateescape"


class KAError(ValueError):
    pass


@dataclass
class Variant:
    """Типизированное значение DAVA VariantType."""

    type: int
    value: Any

    def __repr__(self) -> str:  # pragma: no cover
        tname = TYPE_NAMES.get(self.type, f"?{self.type}")
        v = self.value
        if isinstance(v, (bytes, bytearray)) and len(v) > 24:
            v = f"<{len(v)} bytes>"
        return f"Variant({tname}, {v!r})"

    # --- удобные конструкторы ---
    @staticmethod
    def boolean(v: bool) -> "Variant":
        return Variant(TYPE_BOOLEAN, bool(v))

    @staticmethod
    def int32(v: int) -> "Variant":
        return Variant(TYPE_INT32, int(v))

    @staticmethod
    def uint32(v: int) -> "Variant":
        return Variant(TYPE_UINT32, int(v))

    @staticmethod
    def uint64(v: int) -> "Variant":
        return Variant(TYPE_UINT64, int(v))

    @staticmethod
    def float_(v: float) -> "Variant":
        return Variant(TYPE_FLOAT, float(v))

    @staticmethod
    def string(v: str) -> "Variant":
        return Variant(TYPE_STRING, v)

    @staticmethod
    def fastname(v: str) -> "Variant":
        return Variant(TYPE_FASTNAME, v)

    @staticmethod
    def byte_array(v: bytes) -> "Variant":
        return Variant(TYPE_BYTE_ARRAY, bytes(v))

    @staticmethod
    def matrix4(v) -> "Variant":
        t = tuple(float(x) for x in v)
        if len(t) != 16:
            raise ValueError("matrix4: нужно 16 чисел")
        return Variant(TYPE_MATRIX4, t)

    @staticmethod
    def aabbox3(v) -> "Variant":
        t = tuple(float(x) for x in v)
        if len(t) != 6:
            raise ValueError("aabbox3: нужно 6 чисел (min.xyz, max.xyz)")
        return Variant(TYPE_AABBOX3, t)

    @staticmethod
    def archive(v: "KeyedArchive") -> "Variant":
        return Variant(TYPE_KEYED_ARCHIVE, v)


def _read_exact(buf: io.BytesIO, n: int) -> bytes:
    data = buf.read(n)
    if len(data) != n:
        raise KAError(f"обрыв данных: нужно {n} байт, есть {len(data)}")
    return data


def read_variant(buf: io.BytesIO) -> Variant:
    vtype = _read_exact(buf, 1)[0]
    if vtype == TYPE_NONE:
        return Variant(TYPE_NONE, None)
    if vtype == TYPE_BOOLEAN:
        return Variant(vtype, _read_exact(buf, 1)[0] != 0)
    if vtype in _SCALARS:
        fmt = _SCALARS[vtype]
        (v,) = struct.unpack(fmt, _read_exact(buf, struct.calcsize(fmt)))
        return Variant(vtype, v)
    if vtype in _STRING_TYPES:
        (n,) = struct.unpack("<i", _read_exact(buf, 4))
        s = _read_exact(buf, n).decode(STRING_ENCODING, STRING_ERRORS)
        return Variant(vtype, s)
    if vtype == TYPE_WIDE_STRING:
        (n,) = struct.unpack("<i", _read_exact(buf, 4))
        raw = _read_exact(buf, n * WCHAR_SIZE)
        return Variant(vtype, raw.decode(_WCHAR_ENC[WCHAR_SIZE], STRING_ERRORS))
    if vtype == TYPE_BYTE_ARRAY:
        (n,) = struct.unpack("<i", _read_exact(buf, 4))
        return Variant(vtype, _read_exact(buf, n))
    if vtype == TYPE_KEYED_ARCHIVE:
        (n,) = struct.unpack("<i", _read_exact(buf, 4))
        return Variant(vtype, KeyedArchive.from_bytes(_read_exact(buf, n)))
    if vtype in _FLOAT_COUNTS:
        cnt = _FLOAT_COUNTS[vtype]
        vals = struct.unpack(f"<{cnt}f", _read_exact(buf, cnt * 4))
        return Variant(vtype, vals)
    raise KAError(f"неизвестный тип VariantType: {vtype}")


def write_variant(out: io.BytesIO, var: Variant) -> None:
    vtype = var.type
    out.write(bytes([vtype]))
    if vtype == TYPE_NONE:
        return
    if vtype == TYPE_BOOLEAN:
        out.write(b"\x01" if var.value else b"\x00")
        return
    if vtype in _SCALARS:
        out.write(struct.pack(_SCALARS[vtype], var.value))
        return
    if vtype in _STRING_TYPES:
        data = var.value.encode(STRING_ENCODING, STRING_ERRORS)
        out.write(struct.pack("<i", len(data)))
        out.write(data)
        return
    if vtype == TYPE_WIDE_STRING:
        data = var.value.encode(_WCHAR_ENC[WCHAR_SIZE], STRING_ERRORS)
        out.write(struct.pack("<i", len(var.value)))
        out.write(data)
        return
    if vtype == TYPE_BYTE_ARRAY:
        out.write(struct.pack("<i", len(var.value)))
        out.write(var.value)
        return
    if vtype == TYPE_KEYED_ARCHIVE:
        data = var.value.to_bytes()
        out.write(struct.pack("<i", len(data)))
        out.write(data)
        return
    if vtype in _FLOAT_COUNTS:
        cnt = _FLOAT_COUNTS[vtype]
        out.write(struct.pack(f"<{cnt}f", *var.value))
        return
    raise KAError(f"не умею сериализовать тип: {vtype}")


class KeyedArchive:
    """Словарь ключ -> Variant с сохранением исходных байтов.

    Пока архив (и вложенные архивы) не менялись, to_bytes() возвращает
    исходные байты как есть.
    """

    MAGIC = b"KA"
    SUPPORTED_VERSION = 1

    def __init__(self) -> None:
        self.version: int = self.SUPPORTED_VERSION
        self.items: dict[str, Variant] = {}
        self._raw: bytes | None = None
        self._dirty: bool = False

    # --- парсинг ---
    @classmethod
    def from_stream(cls, buf: io.BytesIO) -> "KeyedArchive":
        """Читает архив из потока ровно столько, сколько он занимает."""
        start = buf.tell()
        magic = _read_exact(buf, 2)
        if magic != cls.MAGIC:
            raise KAError(
                f"нет маркера 'KA' на смещении {start} (получено {magic!r})"
            )
        (version,) = struct.unpack("<H", _read_exact(buf, 2))
        if version != cls.SUPPORTED_VERSION:
            raise KAError(
                f"KeyedArchive версии {version} не поддерживается (смещение "
                f"{start}). Реализована версия 1 — сверьте KeyedArchive.cpp "
                f"в исходниках DAVA вашего клиента и расширьте парсер."
            )
        arc = cls()
        arc.version = version
        (count,) = struct.unpack("<I", _read_exact(buf, 4))
        for _ in range(count):
            key = read_variant(buf)
            if key.type not in _STRING_TYPES:
                raise KAError(f"ключ архива не строка: {key!r}")
            arc.items[key.value] = read_variant(buf)
        end = buf.tell()
        buf.seek(start)
        arc._raw = buf.read(end - start)
        return arc

    @classmethod
    def from_bytes(cls, data: bytes) -> "KeyedArchive":
        buf = io.BytesIO(data)
        arc = cls.from_stream(buf)
        if buf.read(1):
            raise KAError("после архива остались лишние байты")
        return arc

    # --- сериализация ---
    def is_dirty(self) -> bool:
        if self._dirty or self._raw is None:
            return True
        return any(
            v.type == TYPE_KEYED_ARCHIVE and v.value.is_dirty()
            for v in self.items.values()
        )

    def to_bytes(self) -> bytes:
        if self._raw is not None and not self.is_dirty():
            return self._raw
        out = io.BytesIO()
        out.write(self.MAGIC)
        out.write(struct.pack("<H", self.SUPPORTED_VERSION))
        out.write(struct.pack("<I", len(self.items)))
        for key, value in self.items.items():
            write_variant(out, Variant(TYPE_STRING, key))
            write_variant(out, value)
        return out.getvalue()

    # --- доступ к данным ---
    def __contains__(self, key: str) -> bool:
        return key in self.items

    def __iter__(self) -> Iterator[str]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def get(self, key: str, default: Any = None) -> Any:
        """Возвращает «голое» значение (без обёртки Variant)."""
        var = self.items.get(key)
        return default if var is None else var.value

    def get_variant(self, key: str) -> Variant | None:
        return self.items.get(key)

    def set(self, key: str, var: Variant) -> None:
        self.items[key] = var
        self._dirty = True

    def delete(self, key: str) -> None:
        if key in self.items:
            del self.items[key]
            self._dirty = True

    def clone(self) -> "KeyedArchive":
        """Глубокая копия (копия сразу считается изменённой)."""
        arc = KeyedArchive()
        for k, v in self.items.items():
            if v.type == TYPE_KEYED_ARCHIVE:
                arc.items[k] = Variant(TYPE_KEYED_ARCHIVE, v.value.clone())
            else:
                arc.items[k] = Variant(v.type, v.value)
        arc._dirty = True
        return arc

    def __repr__(self) -> str:  # pragma: no cover
        return f"KeyedArchive({list(self.items)!r})"
