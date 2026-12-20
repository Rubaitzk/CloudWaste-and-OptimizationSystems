# Handy shortcuts (Linux/macOS/WSL). On plain Windows just copy the commands.
up:        ; cp -n .env.example .env; docker compose up -d --build
down:      ; docker compose down
reset:     ; docker compose down -v          # also deletes the database volume
logs:      ; docker compose logs -f --tail=50 api worker
seed:      ; docker compose --profile sim run --rm simulator --tenants 3 --vms-per-tenant 40 --backfill-days 14 --tick-seconds 30 --ticks 10
test:      ; python -m pytest -q tests
scale-low:    ; docker compose up -d --scale api=1 --scale worker=1
scale-normal: ; docker compose up -d --scale api=2 --scale worker=3
scale-peak:   ; docker compose up -d --scale api=4 --scale worker=6
ps:        ; docker compose ps && docker stats --no-stream
