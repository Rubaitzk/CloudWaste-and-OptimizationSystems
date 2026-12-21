"""Point-in-time recovery from the base backup and the archived WAL (RDS point-in-time restore in the design).

  python scripts/pitr.py backup                         take a base backup into the WAL volume
  python scripts/pitr.py restore --to "<UTC time>"      start a separate database 'pitr' with the data as of that time
  python scripts/pitr.py drill                          prove it: write a row, delete it, recover to before the delete
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "cloudwaste-pitr"


def run(*args: str, check: bool = True) -> str:
    r = subprocess.run(list(args), cwd=ROOT, capture_output=True, text=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    if check and r.returncode:
        raise SystemExit(r.stderr.strip() or r.stdout)
    return r.stdout.strip()


def primary(statement: str) -> str:
    return run("docker", "compose", "exec", "-T", "postgres", "sh", "-c",
               f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{statement}"')


def restored(statement: str) -> str:
    return run("docker", "exec", NAME, "sh", "-c", f'psql -U "$PGUSER" -d "$PGDATABASE" -tAc "{statement}"')


def backup() -> str:
    name = datetime.now(timezone.utc).strftime("base-%Y%m%dT%H%M%S")
    run("docker", "compose", "exec", "-T", "-u", "postgres", "postgres", "sh", "-c",
        f'pg_basebackup -U "$POSTGRES_USER" -D /wal/{name} -X none -c fast')
    return name


def restore(to: str, base: str | None = None) -> float:
    started = time.time()
    postgres = run("docker", "compose", "ps", "-q", "postgres")
    image, user, db = run("docker", "inspect", postgres, "--format", "{{.Config.Image}}"), "", ""
    for line in run("docker", "inspect", postgres, "--format", "{{range .Config.Env}}{{println .}}{{end}}").splitlines():
        key, _, value = line.partition("=")
        user, db = (value if key == "POSTGRES_USER" else user), (value if key == "POSTGRES_DB" else db)
    wal = run("docker", "inspect", postgres, "--format",
              '{{range .Mounts}}{{if eq .Destination "/wal"}}{{.Name}}{{end}}{{end}}')
    pick = base or "$(ls -d /wal/base-* | tail -1 | xargs basename)"
    script = (f'd=/var/lib/postgresql/data; cp -a /wal/{pick}/. $d/ && chown -R postgres $d && chmod 700 $d && '
              'touch $d/recovery.signal && rm -f $d/standby.signal && '
              'exec gosu postgres postgres -c "restore_command=gunzip -c /wal/%f.gz > %p" '
              f'-c "recovery_target_time={to}" -c recovery_target_action=promote -c archive_mode=off')
    run("docker", "rm", "-f", NAME, check=False)
    run("docker", "run", "-d", "--name", NAME, "-v", f"{wal}:/wal:ro", "-e", f"PGUSER={user}", "-e", f"PGDATABASE={db}",
        "--entrypoint", "sh", image, "-c", script)
    while time.time() - started < 600:
        try:
            if restored("select pg_is_in_recovery()") == "f":
                return round(time.time() - started, 1)
        except SystemExit:
            if run("docker", "inspect", NAME, "--format", "{{.State.Running}}", check=False) != "true":
                raise SystemExit(run("docker", "logs", "--tail", "20", NAME, check=False))
        time.sleep(1)
    raise SystemExit("restore did not finish in 10 minutes")


def drill() -> None:
    base = backup()
    primary("create table if not exists pitr_drill(note text); insert into pitr_drill values ('keep me')")
    time.sleep(2)
    target = primary("select now()")
    time.sleep(2)
    primary("delete from pitr_drill")
    primary("select pg_switch_wal()")
    time.sleep(5)
    seconds = restore(target, base)
    result = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "recovered_to": target,
              "restore_seconds": seconds, "rows_on_primary": int(primary("select count(*) from pitr_drill")),
              "rows_after_restore": int(restored("select count(*) from pitr_drill")),
              "max_archive_delay_s": 60}
    run("docker", "rm", "-f", "-v", NAME)
    primary("drop table pitr_drill")
    (ROOT / "results" / "pitr.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["backup", "restore", "drill"])
    ap.add_argument("--to")
    a = ap.parse_args()
    if a.action == "backup":
        print(backup())
    elif a.action == "drill":
        drill()
    elif not a.to:
        ap.error("restore needs --to")
    else:
        print(f"restored in {restore(a.to)} s; database is in container {NAME}")
