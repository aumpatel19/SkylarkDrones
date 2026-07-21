# Horizon — monday.com Business Intelligence Agent

Ask business questions in plain English ("How's our pipeline for the energy
sector this quarter?") and get accurate, caveat-aware answers computed from
**live monday.com data** across two boards — Deals (sales) and Work Orders
(delivery). Horizon states its assumptions, flags data-quality issues, and can
generate a ready-to-send Leadership Update on demand.

> **Live demo:** _frontend_ → `<your-vercel-url>` · _API_ → `<your-render-url>`

---

## Architecture

```
                 ┌──────────────────────────┐
   Browser  ───▶ │  React 18 + Vite + TW     │   Vercel (static SPA)
                 │  Flight Console UI         │
                 └─────────────┬─────────────┘
                               │  HTTPS  (VITE_API_BASE_URL)
                               ▼
                 ┌──────────────────────────┐
                 │  FastAPI (Python 3.11)     │   Render (web service)
                 │  /api/chat  /api/status    │
                 │  /api/leadership-update    │
                 │                            │
                 │  agent.py  ── tool loop ──▶│──▶ Groq API (openai/gpt-oss-120b)
                 │  summarizer.py (digests)   │
                 │  cleaner.py  (resilience)  │
                 │  monday_client.py          │──▶ monday.com GraphQL v2
                 │    • cursor pagination     │      (read-only, API-token auth)
                 │    • 5-min TTL cache        │
                 └──────────────────────────┘
```

- **`monday_client.py`** — cursor-paginated GraphQL fetch, dynamic column→role
  mapping (fuzzy, never hardcoded), in-process 5-minute TTL cache.
- **`cleaner.py`** — the data-resilience layer: parses messy dates/money,
  canonicalizes categorical text, builds cross-board client keys, and emits a
  transparent quality report. **Never drops a record.**
- **`agent.py`** — a hand-rolled Groq (OpenAI-compatible) tool-call loop (no framework) with
  two tools (`get_deals`, `get_work_orders`) that return cleaned data.

No database: monday.com is the source of truth; the cache only smooths rate
limits and cold starts (see [DECISIONS.md](DECISIONS.md)).

---

## monday.com setup

1. **Create two boards** by importing your CSVs into monday.com — one for Deals,
   one for Work Orders. (The app reads them live via the API; no data files live
   in this repo.)
2. **Recommended column types** so the fuzzy mapper and cleaner work best:
   - Deals: *Deal Value* → **Numbers**; *Close Date* → **Date**; *Sector* →
     **Dropdown/Status**; *Stage* → **Status**; *Client* → **Text**; *Owner* →
     **People/Text**.
   - Work Orders: *Amount* → **Numbers**; *Status* → **Status**; *Start Date* /
     *Due Date* → **Date**; *Client* → **Text**; *Owner* → **People/Text**.
   - Column *names* can vary — the mapper matches synonyms (industry/vertical →
     sector, company/account → client, etc.). Messy values are fine; the cleaner
     normalizes them.
3. **API token:** monday.com → your avatar → **Developers** → **My Access
   Tokens** → copy the personal API v2 token → `MONDAY_API_TOKEN`.
4. **Board IDs:** open each board; the ID is the number in the URL
   (`.../boards/<BOARD_ID>`). Put them in `MONDAY_DEALS_BOARD_ID` and
   `MONDAY_WORK_ORDERS_BOARD_ID`.

---

## Local run

### Backend (FastAPI)

```bash
cd horizon-bi-agent/backend
python -m venv .venv
# Windows:  .venv\Scripts\activate     macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in the values
uvicorn app.main:app --reload   # http://localhost:8000  (docs at /docs)
pytest                          # runs the cleaner unit tests
```

### Frontend (React + Vite)

```bash
cd horizon-bi-agent/frontend
npm install
cp .env.example .env            # set VITE_API_BASE_URL=http://localhost:8000
npm run dev                     # http://localhost:5173
```

---

## Environment variables

### Backend (`horizon-bi-agent/backend/.env`)

| Variable | Required | Description |
|---|---|---|
| `MONDAY_API_TOKEN` | yes | monday.com personal API v2 token |
| `MONDAY_DEALS_BOARD_ID` | yes | Board ID for Deals |
| `MONDAY_WORK_ORDERS_BOARD_ID` | yes | Board ID for Work Orders |
| `GROQ_API_KEY` | yes | Groq API key (console.groq.com/keys) |
| `GROQ_MODEL` | no | Defaults to `openai/gpt-oss-120b` |
| `ALLOWED_ORIGINS` | yes (prod) | Comma-separated CORS origins (your Vercel URL) |
| `CACHE_TTL_SECONDS` | no | Board cache TTL; default `300` |

### Frontend (`horizon-bi-agent/frontend/.env`)

| Variable | Required | Description |
|---|---|---|
| `VITE_API_BASE_URL` | yes | Backend base URL (no trailing slash) |

Secrets are read only from the environment — none are ever committed.

---

## Deploy

### Backend → Render

1. Push this repo to GitHub.
2. Render → **New** → **Web Service** → connect the repo. Render reads
   [`backend/render.yaml`](backend/render.yaml) (root dir `horizon-bi-agent/backend`,
   start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check
   `/api/health`).
3. In the service **Environment**, set: `MONDAY_API_TOKEN`,
   `MONDAY_DEALS_BOARD_ID`, `MONDAY_WORK_ORDERS_BOARD_ID`, `GROQ_API_KEY`,
   and `ALLOWED_ORIGINS` = your Vercel URL (e.g. `https://horizon.vercel.app`).
4. Deploy, then note the service URL (e.g. `https://horizon-api.onrender.com`).

> **Render free tier cold-starts (~30s)** after idle. The frontend uses a **65s
> fetch timeout**, so the first request after a nap waits rather than failing;
> the telemetry bar shows OFFLINE only if the call genuinely errors.

### Frontend → Vercel

1. Vercel → **New Project** → import the repo → set **Root Directory** to
   `horizon-bi-agent/frontend`.
2. Framework preset: **Vite**. Build `npm run build`, output `dist`.
   [`vercel.json`](frontend/vercel.json) handles SPA rewrites.
3. Set env var `VITE_API_BASE_URL` = your Render URL (from the step above).
4. Deploy. Then, back on Render, make sure `ALLOWED_ORIGINS` includes the final
   Vercel URL and redeploy the backend if you changed it.

---

## Design notes — "Flight Console"

The UI references what Skylark does — aerial mapping and drone ops. A clean
enterprise light theme with a dark **HUD telemetry strip**, aviation-orange
accent, and a signature detail: **every number** (metrics, timestamps, the
telemetry bar) renders in **IBM Plex Mono**. Headings use Space Grotesk, body
uses Inter. Motion is limited to 150–200ms ease-out (message fade-slide, chip
lift, typing dots) and respects `prefers-reduced-motion`.
