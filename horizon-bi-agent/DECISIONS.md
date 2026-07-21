# DECISIONS.md — Horizon BI Agent

A short log of the choices made while building Horizon, and why. Where the PRD
left a detail unspecified, the simplest production-quality option was taken and
recorded here.

## Assumptions

- **Calendar periods.** "This quarter" = the current *calendar* quarter (e.g.
  Q3 2026 = Jul 1 – Sep 30); "this month" = the current calendar month. No
  fiscal-year offset is assumed. The agent always states the exact date range it
  filtered on.
- **"Revenue".** Interpreted as **closed-won deal value** unless the user
  explicitly asks about invoiced/billed work-order amounts. The agent states
  this assumption rather than silently guessing when the word is ambiguous.
- **Currency.** Amounts are assumed **INR** by default and formatted with Indian
  conventions (₹, lakh/crore) when the data looks like INR; the money parser
  understands `k`, `L`/`lakh`, `Cr`/`crore`, `M`, `₹`, `$`, `Rs.`, `INR`, and
  Indian digit grouping.
- **Cross-board join key.** Client name is the join key between Deals and Work
  Orders. Names are reduced to a `client_key` (lowercased, punctuation-stripped)
  and fuzzy-linked at **≥ 92** similarity so minor variants/typos still join.
- **Column mapping.** Column titles are **never hardcoded**. Columns are
  discovered from the board schema and mapped to canonical roles
  (`value`, `amount`, `close_date`, `sector`, `stage`, `client`, `status`,
  `start_date`, `due_date`, `owner`) via case-insensitive fuzzy matching
  (rapidfuzz, ≥ 85) against a small synonym table. Unmapped columns are kept as
  extra fields and logged.
- **Text canonicalization.** Sector / stage / status values are trimmed,
  whitespace-collapsed, title-cased, then fuzzy-merged (≥ 88) to canonical
  values; every non-trivial merge (e.g. `enery → Energy`) is recorded in the
  quality report.

## Trade-offs

- **FastAPI + React over Streamlit.** The role is full-stack, so a real API +
  SPA surface (typed contracts, CORS, error envelope, component system) better
  demonstrates the relevant skills than a single-file Streamlit app.
- **GraphQL API over MCP.** Direct GraphQL is trivially hostable, debuggable,
  and lets us own pagination explicitly (`items_page` cursor loop). MCP would
  add a moving part with no benefit for a two-board, read-only workload.
- **No database — monday.com is the source of truth.** A 5-minute in-process
  TTL cache balances freshness against monday.com rate limits and Render cold
  starts. The cost is that horizontal scaling would give each instance its own
  cache; documented as a scaling path rather than solved prematurely.
- **Server-side digests over raw rows in-context.** The real boards are larger
  than the brief assumed (346 deals, 176 work orders) and Groq's free tier caps
  a request at 12k tokens/min — dumping raw rows was ~41k tokens (HTTP 413). So
  `summarizer.py` computes a compact per-board digest (breakdowns by
  stage/status/sector/month, top items, delayed orders, per-client rollup,
  win-rate by sector) that fits in ~2k tokens/board while reflecting every
  record. Key figures — totals, per-sector sums, win rates — are computed in
  Python and passed as pre-formatted `Rs X Cr` strings, so the model quotes
  rather than does error-prone arithmetic or currency grouping. Date-coverage
  hints (e.g. "26/346 deals have a close date") let it refuse unreliable
  period filters honestly. This directly raised answer accuracy.
- **LLM = Groq `openai/gpt-oss-120b`.** Chosen over Llama-3.3-70b for stronger
  instruction-following and arithmetic on the digests; swappable via `GROQ_MODEL`.
- **Hand-rolled tool loop, no agent framework.** A ~6-round `tool_use` loop is
  small enough to read line-by-line and keeps control over error handling and
  the data-honesty rules — exactly what the interview walkthrough needs.
- **Cleaning never drops records.** Missing/invalid fields become `None` and are
  counted; nothing is silently discarded, so totals stay honest and caveats are
  surfaced from the quality report.

## Leadership Updates — interpretation

The PRD's "help prepare data for leadership updates" was interpreted as **a
one-click, ready-to-send weekly exec summary generated from live data**. It is
built as a fixed prompt routed through the same agent (so it reuses the tools,
cleaning, and cross-board synthesis) and returns markdown with fixed sections
(Executive Summary · Sales Pipeline · Delivery & Operations · Sector Highlights ·
Risks & Watch Items · Data Caveats). It is the artifact a founder actually needs,
and it exercises the whole pipeline in one action.

## Notes / deviations

- **Local Python is 3.13; deploy target is 3.11.** `render.yaml` pins
  `PYTHON_VERSION=3.11.9`. No 3.11-only or 3.13-only APIs are used.
- **Debug route from the build plan was omitted.** The plan suggested a
  temporary route to eyeball live board fetches; since it had to be removed
  anyway and would only run with live credentials, it was left out. Column
  mapping and cell extraction are covered by direct unit checks instead.
- **LLM provider is Groq** (OpenAI-compatible function calling), chosen for a
  generous free tier and fast inference. The model id is read from config
  (`GROQ_MODEL`, default `openai/gpt-oss-120b`) so it can be changed without
  code edits. The tool-loop is provider-shaped but small; swapping providers
  touches only `agent.py`.
- **`pandas` dropped from the stack.** It was in the brief's locked list but is
  genuinely unused — cleaning uses `python-dateutil`, `rapidfuzz`, and the
  stdlib. Removing it keeps the serverless bundle small enough to run the backend
  as a Vercel Python function.
- **Deployable fully on Vercel.** The backend ships a Vercel serverless entry
  (`backend/api/index.py` + `backend/vercel.json`) so frontend (static) and
  backend (function) can both run on Vercel; Render remains an option via
  `render.yaml`. The same FastAPI `app` runs unchanged in local uvicorn, Render,
  and Vercel. Route timeouts are 55s to stay under Vercel's 60s function cap.

## With more time

- Inline charts in answers (Recharts) and streaming responses.
- A response-eval suite over a fixed question set to guard against regressions.
- Semantic caching of repeated questions.
- Scheduled email digest of the leadership update.
- GraphQL `query_params` pushdown filtering for large boards + a code-execution
  tool for heavy aggregation.
- Auth in front of the app for multi-tenant use.
