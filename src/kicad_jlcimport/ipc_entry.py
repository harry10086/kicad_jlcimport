#!/usr/bin/env python3
"""KiCad IPC API plugin entrypoint for JLCImport (KiCad 9/10/11+).

Invoked by KiCad's IPC plugin runtime via ``plugins/plugin.json``.
"""

import os
import sys

# Ensure the directory containing the bundled ``kicad_jlcimport`` package is importable.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from kicad_jlcimport.gui_entry import main  # noqa: E402

if __name__ == "__main__":
    main()
