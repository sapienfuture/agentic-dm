# D&D Dungeon Master Assistant

A FastAPI + Neo4j backend and a Next.js app (`web/`) that run a D&D 5e game from your own
books. The first goal is a solo game with Claude as the DM, with rules quoted word for word
from your own D&D Beyond books. The plan is in [docs/plans/roadmap.md](docs/plans/roadmap.md).

This repo is public. Books, D&D Beyond harvests, transcripts and keys stay out of git:
everything under `data/` and every `.env` is gitignored.

## What works today

- **Canon retrieval** (`backend/canon/`): sourcebook pages become sections in a Neo4j graph;
  rules passages are verbatim slices of section text, never model prose. The SRD PDF is read
  directly (`backend/canon/srd.py`).
- **DM agent** (`backend/agents/`): one agent for rules lookup, scene description, NPC dialogue
  and generation, driven by OpenAI today. Moving it to Claude is roadmap milestone 2.
- **Campaigns and homebrew** (`backend/campaign/`, `backend/api/routes/homebrew.py`): campaigns
  scoped in the graph, with campaign-owned entities kept apart from book canon.
- **Table and lab routes** (`backend/api/routes/table.py`, `lab.py`): the three routers that
  are mounted, plus the access routes (`access.py`).
- **Typed transcripts** (`backend/transcript/parser.py`): a Discord or "Name: text" transcript
  parsed into speaker turns.
- **Web app** (`web/`): Next.js 16, React 19, Tailwind 4.
- **Sourcebook ingestion by vision** (`backend/scripts/ingest_canon.py`): scanned page images
  transcribed to markdown, cached per page by image hash. Run it with `--estimate` first.
- **D&D Beyond harvest** (`backend/scripts/harvest_ddb.py`): reads books you own, through your
  own account, into the local `data/ddb/` cache.

## Frozen

Built earlier or planned, not being worked on, and not claimed as working:
**Discord NPCs, shops, the battlemap and the player app** (`backend/player/` holds only the
reader and retrieval code for it). Live audio, Deepgram transcription and speaker
identification are not in this tree; they come after solo play (see the roadmap).

## Quick Start

### Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Docker & Docker Compose (for Neo4j)
- OpenAI API key (until the DM agent moves to Claude)
- Node.js `^20.19` or `>=22.12`

### Installation

```bash
git clone https://github.com/sapienfuture/agentic-dm.git
cd agentic-dm

uv sync --all-extras --dev

# Copy environment template, then edit .env with your keys (see Configuration)
cp .env.example .env

# Start Neo4j
docker compose up -d
```

> **Neo4j password**: `NEO4J_PASSWORD` in `.env` must match the credential the database
> was initialized with — `testpassword`, per `docker-compose.yml`. A mismatch surfaces as
> `AuthenticationRateLimit`, not as a wrong-password error, which is confusing. Note that
> `NEO4J_AUTH` in docker-compose only applies when the data volume is first created;
> changing it later has no effect on an existing volume.

> **Healthcheck**: the container reports `unhealthy` even when working correctly. The
> healthcheck shells out to `curl`, which no longer ships in the `neo4j:5-community`
> image. Check `docker logs dnd-neo4j` for `Bolt enabled on 0.0.0.0:7687` instead.

### Running

```bash
# Backend
uvicorn backend.api.main:app --reload --host 0.0.0.0 --port 8000

# Web app (separate terminal)
cd web && npm install && npm run dev
```

- API: `http://localhost:8000` · Swagger: `/docs` · Health: `/health`
- Web app: `http://localhost:3000`

> The web app derives its API base from the host you loaded it on. Override with
> `NEXT_PUBLIC_API_BASE`. `backend/core/config.py` has `api_port: int = 8001`, which the
> uvicorn command above does not read, so pass `--port 8000`.

### Ingesting content

```bash
# Ingest a scanned sourcebook (no text layer) via vision transcription
uv run python -m backend.scripts.ingest_canon data/cos.pdf --estimate   # cost first
uv run python -m backend.scripts.ingest_canon data/cos.pdf --pages 60-64 --skip-embed
uv run python -m backend.scripts.ingest_canon data/cos.pdf
```

> Canon ingestion caches each page by image hash, so only the first run is billed. A full
> 509-page run of Curse of Strahd cost $5.62; every re-run since has billed $0.00.

## API

Three routers are mounted, plus the access routes: `/api/lab` (agent lab: chat, generate),
`/api/homebrew`, and `/api/table` (asking the books, the cast, seats and sessions). Swagger at
`/docs` lists every route.

## Project Structure

```
agentic-dm/
├── backend/
│   ├── api/routes/       # lab, homebrew, table, access
│   ├── agents/           # DM agent, tools, prompts
│   ├── campaign/         # campaigns, characters, sessions, homebrew, maps
│   ├── canon/            # sourcebooks: page images or PDF -> sections -> graph
│   ├── core/             # configuration & database
│   ├── graph/            # Neo4j schema
│   ├── player/           # player-side reader and retrieval (app frozen)
│   ├── transcript/       # typed transcript parsing
│   └── scripts/          # CLI tools
├── web/src/              # Next.js 16 + React 19 + Tailwind 4
├── docs/                 # roadmap, plans, audits
├── evals/                # retrieval eval questions and baselines (section ids only)
├── data/                 # PDFs, books, caches (gitignored)
├── tests/                # test suite
├── docker-compose.yml    # Neo4j service
└── PLAN.md               # architecture plan (lags the code)
```

## Testing

```bash
docker compose up -d neo4j-test
uv run python -m backend.scripts.apply_schema
uv run pytest -q
```

The backend suite runs against a real Neo4j on the test instance (`bolt://localhost:7688`),
never the development database. Tests marked `corpus` need the harvested books and skip in CI.

## Configuration

Environment variables (set in `.env`):

| Variable | Description | Default |
|----------|-------------|---------|
| `OPENAI_API_KEY` | OpenAI API key | Required |
| `OPENAI_MODEL` | Chat model | `gpt-4o-mini` |
| `OPENAI_EMBEDDING_MODEL` | Embedding model | `text-embedding-3-small` |
| `NEO4J_URI` | Neo4j connection | `bolt://localhost:7687` |
| `NEO4J_USER` | Neo4j username | `neo4j` |
| `NEO4J_PASSWORD` | Neo4j password | `testpassword` |
| `RETRIEVAL_TOP_K` | Chunks retrieved | `5` |
| `RERANK_TOP_K` | Chunks after reranking | `3` |
| `API_PORT` | API port (unused when passing `--port`) | `8001` |
| `NEXT_PUBLIC_API_BASE` | Web app -> API base URL (`web/.env`) | derived from the page's own host |

## License

MIT
