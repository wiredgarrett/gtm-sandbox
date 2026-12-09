# gtm-sandbox

Tracker and workspace for the **GTM AI Builder Roadmap: Salesforce + AI in 24 Weeks**.

## What's here

- `gtmtrack/` — Python package with CLI tracker, XP/badges/streaks game logic, SQLite store, markdown + HTML dashboard renderer, and Obsidian sync.
- `tests/` — 33 unit tests covering roadmap data integrity, store operations, game logic, and CLI commands.

## Quick start

```bash
pip install -e .
gtm status          # show current progress
gtm next            # what to do now
gtm done w1-org     # mark a task complete
gtm sync --vault ~/Vault/...  # push notes to Obsidian
```

## Design principles

- **Every point comes from a database row.** There is no direct XP award command.
- **Level is derived from cumulative XP**, not raw gate count, so rank always reflects actual progress.
- **Session XP is capped per day** to prevent farming.
- **Gate retries cost XP** — passing cleanly beats grinding through failures.

## Roadmap phases

| Phase | Weeks | Gate |
|-------|-------|------|
| 1. Setup | 1–2 | Org live, first commit pushed |
| 2. Salesforce Admin | 3–6 | CRUD + security model verified |
| 3. Code | 7–10 | Apex/REST integration working |
| 4. Data & SQL | 11–14 | Queries match reports record-for-record |
| 5. AI Builds | 15–20 | Three agents with evals running end-to-end |
| 6. Operate & Apply | 21–24 | Two builds live with case studies |

See `gtmtrack/roadmap.py` for the full machine-readable task list.
