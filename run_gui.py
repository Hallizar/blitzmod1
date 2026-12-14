"""Прямой запуск BlitzMod Studio без сборки и виртуального окружения.

Из корневой папки репозитория:
    python run_gui.py

Использует пакеты, уже установленные в выбранном интерпретаторе Python.
Ничего не устанавливает и не создаёт при запуске.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Позволяет запускать GUI прямо из папки репозитория, даже если сама папка
# называется не "blitzmod". Внутренние относительные импорты проекта
# продолжают работать как пакет blitzmod.
package = types.ModuleType("blitzmod")
package.__path__ = [str(ROOT)]
package.__package__ = "blitzmod"
sys.modules["blitzmod"] = package

try:
    from blitzmod.gui import main
except ModuleNotFoundError as exc:
    missing = exc.name or "неизвестный модуль"
    print(
        f"Не удалось запустить BlitzMod Studio: не найден модуль {missing}.\n"
        "Проверьте, что необходимые библиотеки уже установлены в этом Python.\n"
        "Например, для GUI нужны PySide6, numpy и pyqtgraph.",
        file=sys.stderr,
    )
    raise

if __name__ == "__main__":
    raise SystemExit(main())
