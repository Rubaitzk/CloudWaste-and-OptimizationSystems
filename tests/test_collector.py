"""Collector retry buffer: nothing is lost while the service is unreachable."""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "simulator"))
from spool import Spool  # noqa: E402


def test_batches_survive_an_outage_and_are_sent_oldest_first(tmp_path):
    spool = Spool(tmp_path)
    for body in (b"one", b"two", b"three"):
        spool.add(body)
    assert spool.flush(lambda b: False) == 0 and len(spool.files()) == 3
    got: list[bytes] = []
    assert Spool(tmp_path).flush(lambda b: got.append(b) is None) == 3       # also after a collector restart
    assert got == [b"one", b"two", b"three"] and spool.files() == []


def test_batches_older_than_24_hours_are_dropped(tmp_path):
    spool = Spool(tmp_path)
    old = tmp_path / f"{int((time.time() - 25 * 3600) * 1e9)}.json.gz"
    old.write_bytes(b"stale")
    assert spool.flush(lambda b: True) == 0 and spool.files() == []
