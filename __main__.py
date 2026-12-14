"""Entry point for BlitzMod CLI and GUI."""
from __future__ import annotations

import sys

if len(sys.argv) > 1 and sys.argv[1].lower() == "gui":
    from .gui import main
    raise SystemExit(main())

from .cli import main

raise SystemExit(main())
