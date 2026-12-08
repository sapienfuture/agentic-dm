"""The design-map check lives in tools/guards (package-free), so put it on the path."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "guards"))
