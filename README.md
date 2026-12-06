# HirePilot

A small recruitment tool built properly: a clean CRUD app for jobs and candidates, plus an AI assistant that answers from **live data and uploaded documents**, **says where each answer came from**, says **"I don't know"** when it has nothing, and **never changes anything without a yes**.

Stack: Django 5 (server-rendered templates + a little vanilla JS), SQLite (or Postgres via `DATABASE_URL`), any OpenAI-compatible LLM API (Groq by default). No frontend build step.

## Run locally

```bash
python -m venv .venv && .venv\Scripts\activate      # source .venv/bin/activate on mac/linux
pip install -r requirements.txt
python manage.py migrate
python manage.py seed                                # demo users, jobs, policy documents, candidates
set GROQ_API_KEY=your_key                            # export on mac/linux; free key at console.groq.com
python manage.py runserver
python manage.py test                                # 32 tests
```

Demo logins (password `demo1234`): `manager`, `recruiter`, `viewer`.

## What is in it

### 1. CRUD app
- Jobs: create, edit, delete. Candidates: create, view, edit, delete, search and filter.
- Pipeline board: Applied, Screening, Interview, Offer, Hired, Rejected; move candidates with the dropdown on each card.
- **Messy CSV import** (`Import CSV`): download `sample_data/messy_candidates.csv`, upload it, and see a preview that cleans it *on purpose* and lists every fix:
  names re-cased (`PATEL, amit` becomes `Amit Patel`), emails lowercased, phones normalised, `2 weeks` becomes 14 days, `Immediate` becomes 0, `Interviewing` becomes Interview, skills deduplicated (`js, reactjs` becomes `JavaScript, React`), role typos fuzzy-matched to existing jobs, new roles created, and invalid emails, duplicates, rows already in the database and blank rows **skipped with a reason**. Nothing is saved until you click Import.

### 2. AI assistant (the "Ask AI" button)
A tool-calling agent. The model never sees the database directly; it can only call these tools:

| Tool | Reads |
|---|---|
| `search_candidates`, `get_candidate`, `list_jobs`, `pipeline_summary` | live database |
| `search_documents` | uploaded `.txt` / `.md` / `.pdf` (BM25 over chunks) |
| `propose_change` | **writes nothing**, only creates a pending proposal |

Example: *"Who can join soon?"* makes the agent search the notice-period policy (which defines "soon" as 30 days or less), then query candidates with that threshold, then answer and cite both.

**Sources.** Every tool result carries a source id (`[C12]` candidate, `[J3]` job, `[D1#2]` document section). The server only shows sources that were really retrieved in that turn *and* cited in the answer; invented ids are stripped. Each source is a link with a snippet.

**"I don't know."** The document search has a relevance floor, so unrelated questions return nothing; the prompt and server fallback both turn "nothing found" into an explicit "I don't know".

### 3. Safe actions
1. The agent calls `propose_change`; the server validates it immediately and stores a `PendingAction` (old value, new value, reason). **Nothing changes.**
2. The chat shows a card with **Confirm / Dismiss**.
3. Confirm calls a separate endpoint which, inside a transaction, re-checks: the proposal belongs to this user and is still pending, the candidate hasn't changed since, and the user's **role permissions** (the same rules the normal UI uses). Only then is it applied.

| Role | May change via assistant |
|---|---|
| viewer | nothing |
| recruiter | `stage` (not into Offer/Hired, can't reopen Hired/Rejected) and `notes` |
| manager | `stage`, `notes`, `notice_period_days` |

Only `stage`, `notes` and `notice_period_days` can ever be proposed; the agent cannot delete or edit anything else. Tool results and documents are treated as data, so a malicious sentence inside an uploaded document cannot make the agent do anything: the worst it can do is propose a change, which a human must still approve and the server must still allow.

## Decisions, in plain words
- **Django, server-rendered.** Fewest moving parts for a CRUD app; no API/SPA split to maintain.
- **Own BM25 instead of a vector DB.** Policy documents are small; keyword search is explainable, free, and has an easy "nothing relevant" cutoff.
- **Plain HTTP to the LLM instead of an SDK.** One small function, works with Groq, OpenAI or any compatible endpoint, easy to fake in tests.
- **Permissions in one module** (`recruit/services/permissions.py`) used by both the UI and the agent, so they cannot drift apart.
- **Stateless chat.** The browser sends the last few messages each turn; the server keeps no chat state.

## Deploy (Vercel)
Vercel auto-detects Django and serves `config/wsgi.py`, which migrates and seeds on cold start. Set environment variables in Vercel:

- `GROQ_API_KEY` (required for the AI)
- `DJANGO_SECRET_KEY` (any long random string)
- `DATABASE_URL` (optional but recommended, e.g. a free Neon Postgres). Without it the demo uses SQLite in `/tmp`, which is **ephemeral**: it re-migrates and re-seeds on cold start, so edits don't persist.

## Layout
```
recruit/models.py            Job, Candidate, Document/DocChunk, PendingAction, Profile(role)
recruit/views.py             CRUD, import, documents, chat + confirm/reject endpoints
recruit/services/agent.py    tool-calling loop, tools, citations, proposals
recruit/services/permissions.py   who may change what
recruit/services/cleaning.py      messy CSV cleaner
recruit/services/retrieval.py     chunking + BM25
recruit/tests.py             cleaning, retrieval, permissions, agent, confirm flow, CRUD
```
