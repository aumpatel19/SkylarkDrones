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

Two options — pick one. Both start by pushing this repo to GitHub.

### Option A — everything on Vercel (two projects, one account)

The frontend deploys as a static Vite build; the backend deploys as a Python
**serverless function** ([`backend/api/index.py`](backend/api/index.py) +
[`backend/vercel.json`](backend/vercel.json) rewrite all routes to the ASGI app).

**A1. Backend project**
1. Vercel → **Add New → Project** → import the repo → **Root Directory** =
   `horizon-bi-agent/backend`.
2. Vercel auto-detects the Python function; no build command needed.
3. **Environment Variables:** `MONDAY_API_TOKEN`, `MONDAY_DEALS_BOARD_ID`,
   `MONDAY_WORK_ORDERS_BOARD_ID`, `GROQ_API_KEY`, `GROQ_MODEL`
   (`openai/gpt-oss-120b`), and `ALLOWED_ORIGINS` (fill in A2's URL after).
4. Deploy → note the URL, e.g. `https://horizon-api.vercel.app`.

**A2. Frontend project**
1. Vercel → **Add New → Project** → import the **same** repo → **Root Directory**
   = `horizon-bi-agent/frontend` (framework preset **Vite**).
2. Env var `VITE_API_BASE_URL` = the backend URL from A1.
3. Deploy → note the URL, then set `ALLOWED_ORIGINS` on the backend project to
   this URL and redeploy the backend.

> **Vercel notes:** serverless functions on the Hobby (free) plan hard-cap at
> **60s** — the app's own timeouts are 55s so it returns a friendly error first.
> The in-process cache is per warm instance (it resets on cold starts, which
> just means an occasional extra monday.com fetch — it degrades gracefully).

### Option B — backend on Render, frontend on Vercel

1. **Render:** New → **Web Service** → repo → root `horizon-bi-agent/backend`.
   Render reads [`backend/render.yaml`](backend/render.yaml) (start
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health `/api/health`).
   Set the same env vars as A1. Note the URL (e.g. `https://horizon-api.onrender.com`).
2. **Vercel:** as in A2, with `VITE_API_BASE_URL` = the Render URL.
3. Set `ALLOWED_ORIGINS` on Render to the Vercel URL and redeploy.

> **Render free tier cold-starts (~30s)** after idle. The frontend's 65s fetch
> timeout waits rather than failing; telemetry shows OFFLINE only on a real error.

---

## Design notes — "Flight Console"

The UI references what Skylark does — aerial mapping and drone ops. A clean
enterprise light theme with a dark **HUD telemetry strip**, aviation-orange
accent, and a signature detail: **every number** (metrics, timestamps, the
telemetry bar) renders in **IBM Plex Mono**. Headings use Space Grotesk, body
uses Inter. Motion is limited to 150–200ms ease-out (message fade-slide, chip
lift, typing dots) and respects `prefers-reduced-motion`.
