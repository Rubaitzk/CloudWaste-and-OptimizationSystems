# Secret audit - 2026-12-20 (before Stage 1)

Scope: every commit and blob on `main` (12 commits, `bb8ce4f`..`572349e`), the working tree (tracked + untracked files),
`.env.example`, `docs/evidence/*`, `results/*`, and the session temp logs outside the repo.

## Method

| Check | Command | Result |
|---|---|---|
| List all commits | `git log --all --oneline` | 12 commits, scaffold + Stage 0 |
| Scan every commit diff for real-looking values | `git log --all -p \| Select-String -Pattern 'cw-stage0\|cw-admin\|cw_[A-Za-z0-9_-]{8,}\|ADMIN_TOKEN\s*=\s*[^$ ]\|POSTGRES_PASSWORD\s*=\s*[^$ ]'` | only the `.env.example` placeholders `change-me`, `change-this-admin-token`, and the `os.getenv(..., "change-this-admin-token")` default in code |
| Pickaxe exact local values | `git log --all --oneline -S "<local postgres password>"` / `-S "<local admin token>"` | no commits |
| Is `.env` tracked? | `git ls-files \| findstr /I env` | only `.env.example` |
| Blobs with `env` in the path | `git rev-list --objects --all \| findstr /I env` | only two `.env.example` blobs (scaffold and API_PORT version) - both placeholders |
| Working tree (except local `.env` and `.git`) | PowerShell `Select-String 'cw-stage0\|cw-admin\|cw_[A-Za-z0-9_-]{10,}'` | no matches |
| `docs/evidence/*` and `results/*` for TOKEN/PASSWORD/SECRET/api_key/`cw_` | PowerShell `Select-String` | one hit: `docs/evidence/stage0_verification.txt:96` mentions the *variable name* `ADMIN_TOKEN` with no value |
| Dangling / unreachable git objects | `git fsck --unreachable --dangling` | none |
| Session temp logs / scratchpad | PowerShell `Select-String '<local admin token>\|<local postgres password>'` | no matches |

## Findings

- **No real secrets were committed to git.** No `cw_...` tenant API keys, no admin token value, no database password
  appears in any commit, blob, dangling object or working-tree file.
- `.env.example` contains **placeholders only**: `POSTGRES_PASSWORD=change-me`, `ADMIN_TOKEN=change-this-admin-token`.
- `.env` (local, gitignored, untracked) holds the Stage 0 working values. Those values appear in no tracked file and no
  git object. Owner will rotate them anyway.
- **No redaction was required** in the repository or its history.

## Actions

- Secret guard added (see `scripts/check_secrets.py`, `.githooks/pre-commit`, `tasks.py check-secrets`); enable once per
  clone with `git config core.hooksPath .githooks`.
- Owner: rotate local secrets and force-push a cleaned history; the agent will not push until the owner confirms.

## Changes since

- Multi-line SELECT statements still run against this repo: re-check with `python tasks.py check-secrets`.
