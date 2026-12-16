# AGENTS.md

## Start here

Read `README.md`, then your lane brief in `agent/lanes/`. Dispatch needs only:
"read README, work on Verdict" (or Fetcher, Extractor, Demo Page, Tests).
Open ONLY your lane brief in `agent/lanes/` and follow it.

### Optional agent skills

The SF Promises-specific `keenable-temporal-audit` skill ships with this repo
(`.agents/skills/`). No external skills are required to develop, test,
or deploy SF Promises.

Install generic skills only when needed, directly from their upstream sources.
For example, `npx skills add microsoft/playwright-cli --skill playwright-cli -g`
installs the Playwright skill without adding files to this checkout.

| Skills | Upstream |
| --- | --- |
| General engineering practices | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) |
| Playwright CLI | [microsoft/playwright-cli](https://github.com/microsoft/playwright-cli) |
| Hugging Face | [huggingface/skills](https://github.com/huggingface/skills) |
| LangGraph | [langchain-ai/langchain-skills](https://github.com/langchain-ai/langchain-skills) |
| Remotion | [remotion-dev/skills](https://github.com/remotion-dev/skills) |
| Impeccable | [pbakaus/impeccable](https://github.com/pbakaus/impeccable) |

Don't commit personal installs or downloaded copies to this public repo.

## Code Map

- `README.md` — dispatch surface: lane table, shared rules, checkpoints
- `agent/lanes/lane-b-fetcher.md` … `lane-f-tests.md` — self-contained lane briefs
- `src/` — `schema.sql`, `checks.py`, `arbitrator.py` (Verdict lane owns)
- `tests/` — functional integration gates are listed in `.github/workflows/ci.yml`;
  the broader local suite remains available for diagnostics.
- `mocks/` — P02/P05 fixtures for advocates and demo
- `SF_PROMISES_WORKSPACE` (default `/mnt/archil/workspace`, the shared Archil disk; mount it per README "Workspace setup") — `promises.db`, `sources/`, `staging/`

## Rules

- Only Verdict writes `promises`/`verdicts`/`verifications`/`quarantined`.
- Lane briefs define owns/touches — stay in your lane's files and tables.
- `.env` out of version control; no secrets in the DB.

## Model routing: Tokens with Taste (default for automated calls)

Automated pipeline calls route through the Tokens with Taste gateway, which
owns provider and model selection from its live catalog (price, balance,
expiry). This repo names no static model IDs, requires no free tier, and
keeps no provider order:

```bash
MODEL_PROVIDER=twt SF_PROMISES_JOB_BUDGET_USD=1.00 \
  python3 -m src.run_live ...
# Gateway transport: TWT_UDS=/run/twt/gateway.sock (preferred) or
# TWT_BASE_URL=http://twt/v1. The gateway keys stay with the gateway.
```

`SF_PROMISES_JOB_BUDGET_USD` is required and explicit: it is sent as the
`X-Max-Cost-Usd` ceiling, a no-eligible-route result blocks the record
without spend, and the served model is recorded as provenance. The legacy
`MODEL_PROVIDER=openrouter|nebius` direct-provider path (free-first, then
Nebius on 429, $5 spend ledger) remains only for manual fallback runs.

For extraction, pass the Pydantic bundle schema as a function tool named
`record_promise_evidence`, force that tool with `tool_choice`, and set
`temperature=0` and `max_tokens=4096`. Parse
`message.tool_calls[0].function.arguments`; if there is no tool call, accept
`message.content` only after removing `<think>...</think>` and then validate
it against the same Pydantic schema. Source quotes must still match saved
bytes exactly.

## Backup and restore

Quiesce all database and source writers first; SQLite backup alone cannot make
a changing source tree application-consistent. Choose new destination paths:

```bash
python3 -m scripts.workspace_backup backup --destination /path/to/backup-UTC-COMMIT
python3 -m scripts.workspace_backup restore --workspace /path/to/backup-UTC-COMMIT --destination /path/to/restore-test
python3 -m scripts.workspace_backup verify --workspace /path/to/restore-test
```

The script uses SQLite's backup API, copies sources/manifests, checks SQLite
`quick_check`/foreign keys, verifies content-addressed filenames and a complete
SHA-256 inventory, and refuses overwrite. Keep writers stopped until completion. Source records may contain historical
absolute paths: recovery must reconcile those paths and evidence provenance
before switching a restored archive into production; this script preserves
the database and saved bytes rather than rewriting historical records.

Retain the last known-good Pages files separately. To roll back publication,
restore that reviewed export, not an unvalidated database-generated replacement.

## Manual utility scripts

These `scripts/` entries are referenced by no CI job, doc, or other code; each
is a manual entry point retained for the purpose below. Run from the
repository root.

- `scripts/autonomous_investigator.py` — manual discovery/investigation
  utility. Queries Keenable (network access and `KEENABLE_API_KEY` required,
  billed usage) and extracts/verifies candidates inside a bounded local
  process. Try a bounded dry run first:
  `python3 -m scripts.autonomous_investigator --entity "SFMTA" --dry-run`.
- `scripts/update-permissions.sh` — local agent-environment helper that merges
  agent-tool permission rules into the Antigravity CLI settings
  (`$SETTINGS_FILE`/`$CONFIG_FILE`, defaulting to `~/.gemini/...`). Modifies
  no repository files; run only when configuring a local agent environment.
- `scripts/fill_investigations.py` — one-shot backfill (2026-11-12) that
  created missing `investigations/<promise_id>.md` records from
  `docs/data.json`; skips records that already exist. Retained for provenance
  of the investigation records. Templates state only recorded-data provenance;
  dossiers are generated summaries, not search logs.
- `scripts/build_outside_the_box_promises.py` — one-shot generator
  (2026-11-12) of the tracked `seeds/outside_the_box_candidates.json`
  (hand-curated outside-the-box promise set with media fields). Retained as
  that seed file's generator of record.
