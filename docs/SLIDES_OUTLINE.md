# Slides outline (12 slides, ~10 minutes)

1. **Cloud waste is expensive** - idle/oversized VMs; our advisory multi-tenant service (Track A).
2. **Architecture as built** - nginx -> api xN -> Redis queue -> worker xN -> PostgreSQL -> Streamlit; autoscaler,
   Prometheus/Grafana. AWS mapping (ALB, ECS, SQS, RDS, CloudWatch). [sys_compose_ps.png]
3. **Live workflow** - ingest -> findings -> S1/S2/S3 -> what-if re-simulation (demo tenant $6,657.60 -> $5,396.16).
   [dash_overview.png, dash_whatif.png]
4. **Multi-tenancy and security** - hashed keys, rotation, roles, PostgreSQL RLS + automated leak test, pip-audit.
5. **Tool result** - 10 seeds: S1+S3 25.5 %, S2+S3 30.9 % saving at <= 0.61 % risk; single strategies fall short;
   no tuning. [RESULTS_STRATEGIES table]
6. **Experiment method** - 350/1,500/5,000 VMs, 60x time compression, 3 reps + static baselines, probe.
7. **3.3 table** - Low/Normal/Peak: 96.8 / 414.1 / 1,497.5 samples/s; ingest p95 71.6 / 65.6 / 143.4 ms;
   $610 / $1,283 / $2,461 per month. [table_3_3.md]
8. **Elasticity** - ramp chart; workers 1 -> 10 -> down; scale-out 16 s; 0 failed requests in scale-in;
   over-prov 1.17 (met), under-prov 23.6 % (not met); 28.1 % cheaper than static Peak. [ramp_timeline.png]
9. **Operations** - API kill 0 failures; worker kill 0 lost jobs; rolling update 0/853 failed with visible behaviour
   change + rollback; backup 28 s / restore 58 s; Postgres restart = SPOF.
10. **Economics** - estimate vs measured (Peak -$221/month: fewer nodes; dashboard memory 0.27 MB/session vs 0.4 GB
    assumed); margins 39 / 68 / 81 %. [econ_cost_stack.png]
11. **Customer value** - $100/month for 40 VMs saves $1,544-$1,892/month; break-even 1.55 %. [econ_customer_benefit.png]
12. **Limitations and next steps** - single host, compression, synthetic load, single DB; backlog-proportional scaling,
    CPU-based dashboard scaling, optional real cloud deployment.
