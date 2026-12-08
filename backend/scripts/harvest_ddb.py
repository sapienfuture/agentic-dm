#!/usr/bin/env python3
"""Harvest an owned D&D Beyond book into a local markdown cache.

Harvest only books you own. Output is markdown plus a JSON sidecar per chapter
under gitignored `data/`: the text is copyrighted and must never be committed.
No Neo4j writes, no LLM calls. Sidecars make the walk resumable: a `complete`
chapter whose character count still matches is skipped without a network call.

    uv run python -m backend.scripts.harvest_ddb --book dnd/cos
"""

import argparse
import asyncio
import json
import re
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

DEFAULT_ROOT = Path("data/ddb")

# Slug overrides hold slugs only, no book text, so they are committed (unlike `data/`).
SLUG_DIR = Path(__file__).parent / "ddb_slugs"

# A wrong slug returns a successful call with the 404 page; this string is the only signal.
PAGE_NOT_FOUND = "Page Not Found"

# `readBook`'s own default block size.
DEFAULT_PAGE_SIZE = 50000

# The two-line preamble of every readBook response.
_HEADER_LINES = 2

# On the last block of a paginated read; matched after the header's blank line is gone.
_RANGE_NOTE = re.compile(r"\A\[Characters \d+-\d+ of \d+\. End of chapter\.\]\n\n\n")

# On a truncated block. Character positions, so parts must sum to the stated total.
_TRUNCATION = re.compile(
    r"\n\n\[Content truncated: characters (\d+)-(\d+) of (\d+) total rendered "
    r"characters\. To continue, call [^\]]*\]\Z"
)

# Apostrophes are dropped, not hyphenated, as D&D Beyond does ("van-richtens-tower").
_APOSTROPHES = re.compile(r"[’']")
_NON_SLUG = re.compile(r"[^a-z0-9]+")

# "Ch. 4: Castle Ravenloft" -> "Castle Ravenloft". Appendices keep their prefix, as slugs do.
_CHAPTER_PREFIX = re.compile(r"^ch\.?\s*\d+\s*[:.]\s*", re.IGNORECASE)

_TOC_HEADING = re.compile(r"^###\s+(?!#)(.+?)\s*$", re.MULTILINE)
_TOC_ITEM = re.compile(r"^-\s+(.+?)\s*$", re.MULTILINE)
_CONTENTS = re.compile(r"^##\s+Contents\s*$", re.MULTILINE | re.IGNORECASE)

# `book_slug` is a path ("dnd/cos"), so it cannot name a file directly.
_PATH_SEP = re.compile(r"[/\\]+")

# (book_slug, chapter_slug, offset, limit) -> rendered block. Tests pass a plain coroutine.
Reader = Callable[[str, str | None, int, int], Awaitable[str]]


@dataclass
class TocGroup:
    """One `###` entry in a table of contents, with its bullet children.

    Usually a chapter with in-page anchors; sometimes ("Appendices") a container whose
    children are the chapters. The text can't tell which, so `harvest` asks.
    """

    title: str
    children: list[str] = field(default_factory=list)


@dataclass
class Block:
    """One readBook response with its framing removed."""

    content: str
    next_offset: int | None
    total: int | None


@dataclass
class ChapterRecord:
    """The sidecar written beside each cached chapter."""

    slug: str
    title: str
    chars: int
    calls: int
    fetched_on: str
    complete: bool = True


def slug_filename(book_slug: str) -> str:
    """Flatten a book slug so it can name a directory: `dnd/cos` -> `dnd-cos`."""
    return _PATH_SEP.sub("-", book_slug).strip("-")


def derive_slug(title: str) -> str:
    """Guess a chapter's URL slug from its table-of-contents title.

    Not always right (e.g. a foreword whose slug has words not in its title): see `overrides`.
    """
    stripped = _CHAPTER_PREFIX.sub("", title)
    return _NON_SLUG.sub("-", _APOSTROPHES.sub("", stripped).lower()).strip("-")


def parse_toc(markdown: str) -> list[TocGroup]:
    """Read a book's table of contents into groups of chapter candidates.

    Only text after `## Contents` counts, so the blurb above can't mint chapters.
    """
    contents = _CONTENTS.search(markdown)
    body = markdown[contents.end():] if contents else markdown

    groups: list[TocGroup] = []
    headings = list(_TOC_HEADING.finditer(body))
    for i, match in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        children = [m.group(1).strip() for m in _TOC_ITEM.finditer(body[match.end():end])]
        groups.append(TocGroup(title=match.group(1).strip(), children=children))
    return groups


def is_missing_page(text: str) -> bool:
    """True when a slug resolved to D&D Beyond's 404 page rather than a chapter."""
    return PAGE_NOT_FOUND in text


def strip_block(text: str) -> Block:
    """Remove a readBook response's framing, keeping the rendered text exactly.

    Strips known strings, never whitespace: slices must concatenate byte for byte.
    """
    lines = text.split("\n")
    body = "\n".join(lines[_HEADER_LINES:])

    # The header is followed by a single blank line in every response shape.
    if body.startswith("\n"):
        body = body[1:]

    body = _RANGE_NOTE.sub("", body, count=1)

    truncation = _TRUNCATION.search(body)
    if truncation is None:
        return Block(content=body, next_offset=None, total=None)
    return Block(
        content=body[: truncation.start()],
        next_offset=int(truncation.group(2)),
        total=int(truncation.group(3)),
    )


async def read_chapter(
    reader: Reader,
    book_slug: str,
    chapter_slug: str,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[str, int]:
    """Read one chapter to completion, paging until the server stops truncating.

    Returns the markdown and the call count. The text is checked against the stated
    total; a mismatch means the page re-rendered between calls.
    """
    parts: list[str] = []
    offset = 0
    calls = 0
    total: int | None = None

    while True:
        block = strip_block(await reader(book_slug, chapter_slug, offset, page_size))
        calls += 1
        parts.append(block.content)
        if block.next_offset is None:
            break
        if block.next_offset <= offset:
            raise RuntimeError(
                f"{book_slug}/{chapter_slug}: offset did not advance past {offset}"
            )
        total = block.total
        offset = block.next_offset

    markdown = "".join(parts)
    if total is not None and len(markdown) != total:
        raise RuntimeError(
            f"{book_slug}/{chapter_slug}: reassembled {len(markdown)} characters, "
            f"server reported {total}"
        )
    return markdown, calls


def exit_code(manifest: dict) -> int:
    """0 only when every chapter in the table of contents actually landed.

    Unresolved fails the run like `failed`: a never-located chapter leaves the book
    quietly short and every downstream count still looks consistent.
    """
    return 1 if manifest["failed"] or manifest["unresolved"] else 0


def load_overrides(book_slug: str, path: Path | None = None) -> dict[str, str]:
    """Load title -> slug overrides for a book, if any are recorded."""
    source = path or SLUG_DIR / f"{slug_filename(book_slug)}.json"
    if not source.exists():
        return {}
    return json.loads(source.read_text())


def cached_record(out_dir: Path, slug: str) -> ChapterRecord | None:
    """Return the sidecar for an already-complete chapter, else None.

    The character count is re-checked, so a half-written file is re-fetched.
    """
    sidecar = out_dir / f"{slug}.json"
    markdown = out_dir / f"{slug}.md"
    if not sidecar.exists() or not markdown.exists():
        return None
    try:
        data = json.loads(sidecar.read_text())
    except json.JSONDecodeError:
        return None
    if not data.get("complete"):
        return None
    if data.get("chars") != len(markdown.read_text()):
        return None
    return ChapterRecord(**data)


def write_chapter(out_dir: Path, record: ChapterRecord, markdown: str) -> None:
    """Write a chapter, then its sidecar: the sidecar claims completeness."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{record.slug}.md").write_text(markdown)
    (out_dir / f"{record.slug}.json").write_text(json.dumps(asdict(record), indent=2) + "\n")


async def harvest(
    reader: Reader,
    book_slug: str,
    fetched_on: str,
    out_dir: Path,
    page_size: int = DEFAULT_PAGE_SIZE,
    overrides: dict[str, str] | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    """Walk a book's table of contents and cache every chapter it can resolve.

    A `###` group is tried as a chapter first, then its children if it 404s.
    Groups that resolve to nothing are reported, never skipped silently.
    """
    overrides = overrides or {}
    toc = parse_toc(await reader(book_slug, None, 0, page_size))
    log(f"table of contents: {len(toc)} groups")

    records: list[ChapterRecord] = []
    skipped: list[str] = []
    unresolved: list[str] = []
    aliased: list[dict] = []
    failed: list[dict] = []
    seen: set[str] = set()
    toc_calls = 1
    probe_calls = 0

    async def take(title: str) -> str:
        """Cache one chapter, returning what happened.

        `"duplicate"` does not resolve a group: a child can derive another chapter's slug.
        """
        nonlocal probe_calls
        slug = overrides.get(title) or derive_slug(title)
        if slug in seen:
            return "duplicate"
        cached = cached_record(out_dir, slug)
        if cached is not None:
            seen.add(slug)
            records.append(cached)
            skipped.append(slug)
            log(f"  {slug}: cached ({cached.chars} chars)")
            return "cached"
        try:
            markdown, calls = await read_chapter(reader, book_slug, slug, page_size)
        except Exception as err:  # noqa: BLE001 -- one bad chapter must not end the walk
            failed.append({"title": title, "slug": slug, "error": str(err)})
            log(f"  {slug}: FAILED ({err})")
            return "failed"
        if is_missing_page(markdown):
            probe_calls += calls
            return "missing"
        seen.add(slug)
        record = ChapterRecord(
            slug=slug,
            title=title,
            chars=len(markdown),
            calls=calls,
            fetched_on=fetched_on,
        )
        write_chapter(out_dir, record, markdown)
        records.append(record)
        log(f"  {slug}: {record.chars} chars in {calls} call(s)")
        return "new"

    for group in toc:
        if await take(group.title) != "missing":
            continue
        log(f"  {group.title!r} is not a page; trying its {len(group.children)} children")
        outcomes = {child: await take(child) for child in group.children}
        if any(outcome != "missing" and outcome != "duplicate" for outcome in outcomes.values()):
            continue
        unresolved.append(group.title)
        duplicates = [c for c, o in outcomes.items() if o == "duplicate"]
        if duplicates:
            aliased.append({"group": group.title, "children": duplicates})

    fetch_calls = sum(r.calls for r in records if r.slug not in skipped)
    return {
        "book_slug": book_slug,
        "fetched_on": fetched_on,
        "chapters": [asdict(r) for r in records],
        "chapter_count": len(records),
        "total_chars": sum(r.chars for r in records),
        "calls": toc_calls + fetch_calls + probe_calls,
        "skipped": skipped,
        "unresolved": unresolved,
        "aliased": aliased,
        "failed": failed,
    }


class MCPReader:
    """A `Reader` backed by one long-lived `dndbeyond` MCP session.

    One session per harvest: the server drives a real browser with a login check.
    """

    def __init__(self, command: str, args: list[str]) -> None:
        self._command = command
        self._args = args
        self._session = None
        self._stack = None

    async def __aenter__(self) -> "MCPReader":
        from contextlib import AsyncExitStack

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        params = StdioServerParameters(command=self._command, args=self._args)
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._stack is not None
        await self._stack.__aexit__(*exc)

    async def __call__(
        self, book_slug: str, chapter_slug: str | None, offset: int, limit: int
    ) -> str:
        assert self._session is not None, "MCPReader must be used as an async context manager"
        arguments: dict[str, object] = {"book_slug": book_slug, "offset": offset, "limit": limit}
        if chapter_slug:
            arguments["chapter_slug"] = chapter_slug
        result = await self._session.call_tool("ddb_read_book", arguments)
        text = "\n".join(c.text for c in result.content if getattr(c, "type", None) == "text")
        if result.isError:
            raise RuntimeError(f"ddb_read_book failed for {book_slug}/{chapter_slug}: {text}")
        return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--book", default="dnd/cos", help="book slug, e.g. dnd/cos")
    parser.add_argument("--out", type=Path, default=None, help="cache directory")
    parser.add_argument(
        "--fetched-on",
        default=date.today().isoformat(),
        help="date recorded in every sidecar written by this run",
    )
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--slugs", type=Path, default=None, help="title -> slug override JSON")
    parser.add_argument("--server-command", default="node")
    parser.add_argument(
        "--server-args",
        nargs="+",
        default=["/Users/csinger/projects/ddb-mcp/dist/index.js"],
    )
    parser.add_argument("--manifest", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = args.out or DEFAULT_ROOT / slug_filename(args.book).removeprefix("dnd-")
    overrides = load_overrides(args.book, args.slugs)

    async def run() -> dict:
        async with MCPReader(args.server_command, args.server_args) as reader:
            return await harvest(
                reader,
                args.book,
                fetched_on=args.fetched_on,
                out_dir=out_dir,
                page_size=args.page_size,
                overrides=overrides,
            )

    started = time.monotonic()
    manifest = asyncio.run(run())
    manifest["wall_clock_seconds"] = round(time.monotonic() - started, 1)

    path = args.manifest or out_dir / "manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + "\n")

    print(
        f"{manifest['chapter_count']} chapters, {manifest['total_chars']} chars, "
        f"{manifest['calls']} calls, {manifest['wall_clock_seconds']}s -> {out_dir}"
    )
    if manifest["failed"]:
        print(f"FAILED: {[f['slug'] for f in manifest['failed']]}", file=sys.stderr)
    if manifest["unresolved"]:
        print(f"UNRESOLVED: {manifest['unresolved']}", file=sys.stderr)
    return exit_code(manifest)


if __name__ == "__main__":
    raise SystemExit(main())
