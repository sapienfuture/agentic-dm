"""Content-hash-validated cache for page transcriptions."""

import json
import re
from pathlib import Path

from backend.canon.models import PageTranscript

# A real heading starts a line, including one that opens the document.
_HEADING = re.compile(r"(?m)^##\s+")
# "##" inside a fenced code block is not document structure.
_FENCE = re.compile(r"```.*?```", re.DOTALL)


def _heading_count(markdown: str) -> int:
    return len(_HEADING.findall(_FENCE.sub("", markdown)))


class TranscriptCache:
    """Store page transcripts on disk, keyed by page and validated by image hash.

    Per-page files stay human-browsable; a sidecar hash mismatch is a miss, so a
    changed source PDF re-transcribes.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.pages_dir = self.root / "pages"

    def page_path(self, page_number: int) -> Path:
        return self.pages_dir / f"{page_number:04d}.md"

    def _meta_path(self, page_number: int) -> Path:
        return self.pages_dir / f"{page_number:04d}.json"

    def get(self, page_number: int, sha256: str) -> PageTranscript | None:
        """Return the cached transcript, or None on miss or hash mismatch."""
        md_path = self.page_path(page_number)
        meta_path = self._meta_path(page_number)
        if not md_path.exists() or not meta_path.exists():
            return None

        meta = json.loads(meta_path.read_text())
        if meta.get("image_sha256") != sha256:
            return None

        return PageTranscript(
            page_number=page_number,
            markdown=md_path.read_text(),
            image_sha256=sha256,
            model=meta.get("model", ""),
            status="ok",
            input_tokens=meta.get("input_tokens", 0),
            output_tokens=meta.get("output_tokens", 0),
        )

    def get_best(self, page_numbers: list[int], sha256: str) -> PageTranscript | None:
        """The richest cached transcript among pages sharing one image.

        Transcriptions of a repeated image differ; prefer more headings, then more text.
        """
        candidates = [t for n in page_numbers if (t := self.get(n, sha256)) is not None]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda t: (_heading_count(t.markdown), len(t.markdown)),
        )

    def put(self, transcript: PageTranscript) -> None:
        """Persist a successful transcript. Failures are intentionally not cached."""
        if transcript.status != "ok":
            return

        self.pages_dir.mkdir(parents=True, exist_ok=True)
        self.page_path(transcript.page_number).write_text(transcript.markdown)
        self._meta_path(transcript.page_number).write_text(
            json.dumps(
                {
                    "image_sha256": transcript.image_sha256,
                    "model": transcript.model,
                    "input_tokens": transcript.input_tokens,
                    "output_tokens": transcript.output_tokens,
                },
                indent=2,
            )
        )
