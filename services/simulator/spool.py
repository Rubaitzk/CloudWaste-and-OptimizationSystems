"""Collector-side retry buffer (Assignment 2 Table 4): batches that cannot be delivered are kept on disk for up to 24 hours
and sent again, oldest first. The service de-duplicates samples by (tenant, VM, timestamp), so a resend is harmless."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

MAX_AGE_S = 24 * 3600


class Spool:
    def __init__(self, directory: Path | str, max_age_s: float = MAX_AGE_S):
        self.dir, self.max_age_s = Path(directory), max_age_s
        self.dir.mkdir(parents=True, exist_ok=True)

    def files(self) -> list[Path]:
        return sorted(self.dir.glob("*.json.gz"))

    def add(self, body: bytes) -> None:
        newest = max((int(f.name.split(".")[0]) for f in self.files()), default=0)
        tmp = self.dir / f"{max(time.time_ns(), newest + 1)}.tmp"      # unique and in order, even if the clock has not moved
        tmp.write_bytes(body)
        tmp.rename(tmp.with_suffix(".json.gz"))          # never leave a half-written batch behind

    def flush(self, send: Callable[[bytes], bool]) -> int:
        """Send buffered batches, oldest first. Stops at the first failure. Returns batches delivered."""
        sent = 0
        for f in self.files():
            if time.time() - int(f.name.split(".")[0]) / 1e9 > self.max_age_s:
                f.unlink()
                continue
            if not send(f.read_bytes()):
                break
            f.unlink()
            sent += 1
        return sent
