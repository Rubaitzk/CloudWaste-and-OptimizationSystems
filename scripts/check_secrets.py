#!/usr/bin/env python3
"""Secret guard - fail when staged changes or tracked files look like they contain real secrets.

Usage:
    python scripts/check_secrets.py             # scan all tracked files (full check)
    python scripts/check_secrets.py --staged    # scan added lines in the git index (pre-commit hook)
    python scripts/check_secrets.py --history   # scan every commit in git history

Exit code 1 if anything suspicious is found, 0 otherwise.
Placeholder values (change-me, change-this-admin-token, ${VAR}, <...>, example/dummy/...) are allowed.
Put `secret-scan-allow` in a comment on a line to bypass a deliberate false positive.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

PLACEHOLDER_HINTS = (
    "change-me", "change-this-admin-token", "changeme", "change_me", "change-this",
    "example", "placeholder", "dummy", "redacted", "your-", "your_", "todo", "xxx", "****",
)
ALLOW_MARK = "secret-scan-allow"

# env-style assignment at the start of a line:  KEY=value   or   KEY: value
ENV_ASSIGN_RE = re.compile(
    r"^\s*(?:export\s+)?([A-Za-z0-9_]*"
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|PRIVATE_KEY|CREDENTIAL)"
    r"[A-Za-z0-9_]*)\s*[:=]\s*(.+?)\s*$"
)

# Value patterns that are (almost) certainly a real credential
VALUE_PATTERNS = [
    ("tenant API key (cw_...)", re.compile(r"\bcw_[A-Za-z0-9_-]{16,}")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
URL_CRED_RE = re.compile(r"[a-z][a-z0-9+.-]*://([^\s:/@]+):([^\s@/]+)@")


def is_placeholder(value: str) -> bool:
    v = value.strip().strip("\"'").strip()
    if not v:
        return True
    low = v.lower()
    if low in {"null", "none", "true", "false", "password", "token", "secret"}:
        return True
    if v.startswith("$") or v.startswith("<") or "${" in v:
        return True
    if "{" in v and "}" in v:            # template/f-string interpolation such as {user}:{pw}@
        return True
    if any(h in low for h in PLACEHOLDER_HINTS):
        return True
    if set(v) <= set("*x-_. "):      # things like *** xxx ---
        return True
    return False


def check_line(line: str) -> list[str]:
    """Return a list of human-readable findings for one line."""
    if ALLOW_MARK in line:
        return []
    findings: list[str] = []

    for label, rx in VALUE_PATTERNS:
        if rx.search(line):
            findings.append(label)

    for m in URL_CRED_RE.finditer(line):
        pw = m.group(2)
        if len(pw) >= 4 and not is_placeholder(pw):
            findings.append("URL with embedded password")
            break

    m = ENV_ASSIGN_RE.match(line)
    if m:
        key, value = m.group(1), m.group(2)
        if len(value.strip("\"'")) >= 6 and not is_placeholder(value):
            findings.append(f"credential-like assignment to {key}")
    return findings


Finding = tuple[str, int, str, str]      # location, line number, message, snippet


def _scan_diff(diff_text: str, history: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    location = "?"
    lineno = 0
    for raw in diff_text.splitlines():
        if raw.startswith("commit "):
            commit = raw.split()[1][:12]
            location = commit + ":"
            continue
        if raw.startswith("+++ "):
            p = raw[4:].strip()
            p = p[2:] if p.startswith("b/") else p
            location = f"{location}{p}" if history else p
            continue
        if raw.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw)
            lineno = int(m.group(1)) if m else 0
            continue
        if raw.startswith("+"):          # added line (+++ handled above)
            line = raw[1:]
            for f in check_line(line):
                findings.append((location, lineno, f, line.strip()[:120]))
            lineno += 1
        elif raw.startswith(" "):        # context line
            lineno += 1
    return findings


def scan_staged() -> list[Finding]:
    out = subprocess.run(
        ["git", "diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff"],
        capture_output=True, text=True, errors="replace",
    ).stdout
    return _scan_diff(out)


def scan_history() -> list[Finding]:
    out = subprocess.run(
        ["git", "log", "-p", "--all", "--no-color", "--no-ext-diff", "--unified=0"],
        capture_output=True, text=True, errors="replace",
    ).stdout
    return _scan_diff(out, history=True)


def scan_files(paths: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for p in paths:
        try:
            data = Path(p).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(data.splitlines(), 1):
            for f in check_line(line):
                findings.append((p, i, f, line.strip()[:120]))
    return findings


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, errors="replace").stdout
    return [x for x in out.split("\0") if x]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true", help="scan added lines in the git index (pre-commit)")
    ap.add_argument("--history", action="store_true", help="scan every commit in git history")
    args = ap.parse_args()

    if args.staged:
        findings, mode = scan_staged(), "staged changes"
    elif args.history:
        findings, mode = scan_history(), "git history"
    else:
        findings, mode = scan_files(tracked_files()), "tracked files"

    if not findings:
        print(f"check_secrets: OK - no credential-like values found in {mode}.")
        return 0

    print(f"check_secrets: {len(findings)} suspicious finding(s) in {mode}:")
    for loc, line_no, msg, snippet in findings:
        print(f"  {loc}:{line_no}: {msg}: {snippet}")
    print("Blocked: looks like a real credential. Use a placeholder (see .env.example) or put")
    print("  'secret-scan-allow' in a comment on the line if it is a deliberate false positive.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
