# Plain-English explanations (agent appends one section per stage)

## Stage 0 - The scaffold runs in Docker

**What was built / changed.**
- We got the starter system running on this laptop with Docker Compose: nginx (front door) -> api (xN) -> postgres,
  plus a Redis queue -> worker (xN) -> postgres, a Streamlit dashboard, and a simulator that acts as the collector agent.
- Fixes needed to run it here: (a) `pip install` downloads were timing out through Docker Desktop's slow proxy, so the
  Dockerfiles now use a 300-second timeout and a persistent BuildKit pip cache mount so retries don't re-download;
  (b) TCP port 8080 on this laptop is already held by MiniTool ShadowMaker's backup agent, so the host port for nginx is
  now configurable (`API_PORT` in `.env`; 8081 here, default stays 8080); (c) Windows has no `make`, so `tasks.py` offers
  the same commands; (d) `.gitattributes` forces LF line endings so files mounted into containers don't get Windows CRLF.
- `README.md` quick start rewritten to exactly the commands that worked (plus notes about the port override and the
  first-analysis timing).

**How data flows (one sentence).** The simulator POSTs batches of 5-minute CPU/memory samples to `/v1/ingest` through
nginx; the API stores them in Postgres (idempotent by tenant, VM, timestamp) and pushes an `analyze` job onto a Redis list;
a worker pops the job, computes per-VM statistics in SQL, applies the classification/strategy rules and writes findings and
recommendations; the dashboard reads those tables.

**Why it matters.** This is the evidence that the "cloud architecture" from Assignment 2 actually works locally: a
load-balanced stateless API tier that scales horizontally (`--scale api=3`) and workers that scale independently.

**Three viva questions.**
1. Q: How do you know nginx really load-balances across replicas?
   A: We scaled to 3 API replicas and called `/health` 30 times; the `host` field (container hostname) split 17/12/1 across
   three hosts. We then killed one replica (`docker kill cloudwaste-api-2`); 30 further requests all succeeded and were
   answered by the remaining two hosts.
2. Q: Why did port 8081 appear in your demo?
   A: On this laptop TCP 8080 is already bound by MiniTool ShadowMaker's AgentService, so `docker-compose.yml` makes the
   host port configurable (`API_PORT`, default 8080) and our local `.env` sets 8081. A local-environment difference only.
3. Q: What happened to the first analysis job after seeding 14 days of history?
   A: The very first POST triggered an `analyze` job while the back-fill was still arriving (<7 days present), and a
   60-second throttle (`ANALYSIS_MIN_INTERVAL`) held further jobs. A tick after the throttle expired queued a fresh job
   that saw the full 14 days: 16 idle, 40 over-provisioned, 12 under-provisioned, 52 right-sized; S1/S2/S3 monthly
   savings $2,102.40 / $3,924.48 / $1,937.21.
