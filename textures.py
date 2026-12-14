"""Текстуры: план работ и заготовки (шаг 4 из задания).

Клиенты Blitz используют разные форматы текстур по платформам
(DDS/ETC/PVR) и бинарный дескриптор .tex (TextureDescriptor DAVA,
формат меняется между версиями). Пока инструмент не знает точную
версию дескриптора, безопасная стратегия:

  1. НЕ генерировать .tex с нуля.
  2. Для новой детали использовать существующие текстуры/материалы
     танка (клонирование донора в addpart так и делает).
  3. Когда понадобится своя текстура: взять .tex существующей текстуры
     того же типа, положить рядом свою картинку в том же формате
     (конвертация: texconv/PVRTexTool) и тем же именем, что указано в
     скопированном .tex.

Здесь — только утилита копирования пары «текстура + дескриптор».
"""
from __future__ import annotations

import os
import shutil


def clone_texture(src_tex: str, dst_tex: str) -> list[str]:
    """Копирует .tex и лежащие рядом файлы текстуры с тем же именем.

    Возвращает список созданных файлов. Переименовывает только файлы;
    имя внутри .tex НЕ меняет — формат дескриптора бинарный и
    версионный, править его вслепую опасно.
    """
    if not src_tex.lower().endswith(".tex"):
        raise ValueError("ожидается путь к .tex")
    created: list[str] = []
    src_dir = os.path.dirname(src_tex)
    src_base = os.path.splitext(os.path.basename(src_tex))[0]
    dst_dir = os.path.dirname(dst_tex) or "."
    dst_base = os.path.splitext(os.path.basename(dst_tex))[0]
    os.makedirs(dst_dir, exist_ok=True)
    for fname in os.listdir(src_dir or "."):
        name, ext = os.path.splitext(fname)
        if name == src_base:
            dst = os.path.join(dst_dir, dst_base + ext)
            shutil.copyfile(os.path.join(src_dir, fname), dst)
            created.append(dst)
    if not created:
        raise FileNotFoundError(f"рядом с {src_tex} не найдено файлов")
    return created
