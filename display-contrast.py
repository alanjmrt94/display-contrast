#!/usr/bin/env python3
"""Punto de entrada instalado: delega al paquete display_contrast."""

from __future__ import annotations

import sys
from pathlib import Path

# i18n.py y display_contrast/ viven junto a este archivo (repo o /usr/share/...).
_SHARE = Path(__file__).resolve().parent
if str(_SHARE) not in sys.path:
    sys.path.insert(0, str(_SHARE))

try:
    import dbus  # noqa: F401
except ImportError:
    try:
        from i18n import t as _t_missing
    except ImportError:
        _t_missing = lambda _k: "Falta el paquete python3-dbus."  # noqa: E731
    print(_t_missing("missing_dbus"), file=sys.stderr)
    sys.exit(1)

from display_contrast.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
