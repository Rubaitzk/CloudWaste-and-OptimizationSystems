#!/usr/bin/env bash
# One-command demo (Linux/macOS/WSL/Git Bash): build, start, seed a demo tenant, open the dashboard.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
python tasks.py demo "$@"
