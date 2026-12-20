# Design (Assignment 2) vs implementation - keep this honest and up to date
The brief (3.1) requires you to explain every difference. Add a row the moment something diverges.

| Area | Assignment 2 design | Implementation | Why / consequence |
|---|---|---|---|
| Hosting | AWS: ECS on EC2 (Auto Scaling group), 2 AZs | Docker Compose on one machine (optionally one cloud VM, Stage 9) | No AWS spend/time; costs are *estimated* from AWS list prices (allowed by brief 3.5). No real multi-AZ failover. |
| Load balancer | ALB, health checks | nginx with Docker DNS re-resolution, `proxy_next_upstream`; host port `${API_PORT:-8080}:80` | Same function; no TLS termination yet. Local laptop: API_PORT=8081 (port 8080 is held by MiniTool ShadowMaker AgentService) - environment-only difference, default 8080 stays |
| Queue | Amazon SQS + DLQ | Redis list (`jobs`) | Plain BLPOP loses a job if a worker dies (fixed in Stage 4); no managed DLQ |
| Database | RDS PostgreSQL, Multi-AZ, replica at Peak | PostgreSQL 16 container, single node; `metrics` daily RANGE-partitioned on `ts` (UTC days, default partition), `metrics_hourly` roll-ups, 30-day raw retention (Stage 1) | No standby/replica; backup via pg_dump. Failover not demonstrated. Partitions established by `db/maintenance.py` (worker, Redis-locked, daily) |
| Object storage | S3 (Parquet archive) | hourly roll-ups in Postgres (`metrics_hourly`) + raw partition retention (30 days); no Parquet/S3 archive (Stage 1 choice; tenant CSV/Parquet export comes in Stage 4) | Long-term archive replaced by roll-ups + export; recorded per Stage 1 item 3 |
| Identity | Cognito, MFA, per-tenant hashed API keys | Hashed per-tenant API keys (done); dashboard login simplified | |
| Monitoring | CloudWatch | docker stats, job_log, Prometheus/Grafana (Stage 5) | |
| Autoscaling | ECS service auto scaling + ASG (2-10 nodes) | Stage 6 script scaling containers with `docker compose --scale` | Container scale-out takes seconds, not 2-3 min for a new EC2 node - report measured number, do not claim the design's 15 min lag |
| What-if | Re-run simulation with new sizes | Stage 2 re-run (initially calculated from stored samples) | |
| Workload time | 5-minute ticks, 30 days history | Compressed ticks (e.g. 10 s) and 2-14 days back-fill in experiments | Say the compression factor in the report |
| Scenario sizes | 350 / 1,500 / 5,000 VMs | same targets; reduced if the laptop cannot sustain them (state it) | |
| Docs | Assignment 2 Appendix B says 8 weekdays / 22 weekend days | Should read 22 weekdays / 8 weekend days | typo in the design report |
| Cost table | Table 13 network line: Low 56.02, Peak 153.17 | Appendix C formula gives 55.57 / 148.67 (Normal matches exactly: 1,319.57) | rounding/data-transfer inputs; mention when validating economics |
