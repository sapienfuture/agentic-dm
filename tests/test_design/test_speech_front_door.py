"""Guard: only `backend/speech/` imports a speech library.

Owner of the "N9 live speech" need in docs/design-map.md.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
LIBRARIES = {"whisperlivekit", "mlx_whisper", "faster_whisper", "deepgram"}


def test_only_the_speech_module_imports_a_speech_library():
    offenders = []
    for path in sorted(BACKEND.rglob("*.py")):
        if (BACKEND / "speech") in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            if any(n.split(".")[0] in LIBRARIES for n in names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "speech-library imports outside backend/speech/:\n" + "\n".join(offenders)
