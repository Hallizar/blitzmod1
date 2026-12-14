"""Контейнер .dvpl (WoT Blitz).

Формат: тело файла (сырое или сжатое LZ4), затем 20-байтовый футер:
    uint32 orig_size   — размер распакованных данных
    uint32 comp_size   — размер тела (сжатых данных)
    uint32 crc32       — CRC32 тела (сжатых данных!)
    uint32 type        — 0 = без сжатия, 1 = LZ4, 2 = LZ4HC
    char   magic[4]    — b"DVPL"
Все числа little-endian.
"""
from __future__ import annotations

import struct
import zlib

import lz4.block

MAGIC = b"DVPL"
FOOTER_SIZE = 20

TYPE_NONE = 0
TYPE_LZ4 = 1
TYPE_LZ4HC = 2


class DVPLError(ValueError):
    pass


def unpack(raw: bytes) -> bytes:
    """Распаковывает содержимое .dvpl и возвращает исходные данные."""
    if len(raw) < FOOTER_SIZE or raw[-4:] != MAGIC:
        raise DVPLError("нет маркера DVPL — это не .dvpl файл")
    orig_size, comp_size, crc, ctype = struct.unpack("<IIII", raw[-FOOTER_SIZE:-4])
    body = raw[:-FOOTER_SIZE]
    if len(body) != comp_size:
        raise DVPLError(
            f"размер тела не совпал с футером: {len(body)} != {comp_size}"
        )
    if zlib.crc32(body) & 0xFFFFFFFF != crc:
        raise DVPLError("CRC32 не совпал — файл повреждён")
    if ctype == TYPE_NONE:
        if len(body) != orig_size:
            raise DVPLError("несжатые данные, но размер не совпал с orig_size")
        return body
    if ctype in (TYPE_LZ4, TYPE_LZ4HC):
        data = lz4.block.decompress(body, uncompressed_size=orig_size)
        if len(data) != orig_size:
            raise DVPLError("после распаковки размер не совпал с orig_size")
        return data
    raise DVPLError(f"неизвестный тип сжатия: {ctype}")


def pack(data: bytes, compress: bool = True) -> bytes:
    """Упаковывает данные в контейнер .dvpl.

    compress=True  -> LZ4HC (type=2), как делает сама игра для большинства файлов.
    compress=False -> без сжатия (type=0); .tex файлы игра хранит несжатыми.
    """
    if compress:
        body = lz4.block.compress(data, mode="high_compression", store_size=False)
        ctype = TYPE_LZ4HC
        # Если сжатие не дало выигрыша, игра хранит файл несжатым.
        if len(body) >= len(data):
            body, ctype = data, TYPE_NONE
    else:
        body, ctype = data, TYPE_NONE
    footer = struct.pack(
        "<IIII", len(data), len(body), zlib.crc32(body) & 0xFFFFFFFF, ctype
    ) + MAGIC
    return body + footer


def unpack_file(src: str, dst: str | None = None) -> str:
    """Распаковывает файл .dvpl. По умолчанию убирает расширение .dvpl."""
    with open(src, "rb") as f:
        data = unpack(f.read())
    if dst is None:
        dst = src[:-5] if src.lower().endswith(".dvpl") else src + ".out"
    with open(dst, "wb") as f:
        f.write(data)
    return dst


def pack_file(src: str, dst: str | None = None, compress: bool = True) -> str:
    """Упаковывает файл в .dvpl. По умолчанию добавляет расширение .dvpl."""
    with open(src, "rb") as f:
        data = f.read()
    if dst is None:
        dst = src + ".dvpl"
    with open(dst, "wb") as f:
        f.write(pack(data, compress=compress))
    return dst
