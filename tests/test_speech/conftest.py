"""The real-engine test is deselected, not skipped, unless asked for.

On Seth's Mac: `uv sync --all-extras --dev --group speech`, then
`RUN_SPEECH_LOCAL=1 uv run pytest tests/test_speech -m speech_local`.
CI never sets it, so no real speech model ever loads there.
"""

import os


def pytest_collection_modifyitems(config, items):
    if os.environ.get("RUN_SPEECH_LOCAL") == "1":
        return
    kept = [i for i in items if "speech_local" not in i.keywords]
    config.hook.pytest_deselected(items=[i for i in items if i not in kept])
    items[:] = kept
