#!/bin/sh
# Standby database: copy the primary once, then follow it by streaming replication.
set -e
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  mkdir -p "$PGDATA"
  until rm -rf "$PGDATA"/* && chown postgres "$PGDATA" && chmod 700 "$PGDATA" &&
        PGPASSWORD="$REPL_PASSWORD" gosu postgres pg_basebackup -h postgres -U replicator -D "$PGDATA" -R -X stream; do
    echo "waiting for the primary"; sleep 3
  done
fi
exec gosu postgres postgres -c hba_file=/etc/cw/pg_hba.conf -c wal_level=replica -c wal_keep_size=256MB \
  -c archive_mode=on -c archive_timeout=60 \
  -c "archive_command=test -f /wal/%f.gz || (gzip -1 < %p > /wal/%f.tmp && mv /wal/%f.tmp /wal/%f.gz)"
