# Deliverable 3 report / demo outline (fill with REAL results only)

1. **Overview** - problem (1 paragraph), Track A, what was implemented, repo link.
2. **System demonstration (3.1)** - architecture diagram (as built), walk-through of the workflow with screenshots: collector -> API -> queue -> worker -> DB -> dashboard; role of each technology; design-vs-implementation table.
3. **Deployment and resources (3.2)** - table: component | image | replicas | CPU/mem limit | storage | AWS-equivalent | $/month. Commands used to deploy.
4. **Workload and elasticity experiment (3.3)**
   - Method: machine specs, time compression, load generator, what was measured and how, scaling state per scenario.
   - Table (exactly as in the brief):

| Performance metric | Low | Normal | Peak |
|---|---|---|---|
| Number of users/jobs | | | |
| Requests or jobs processed | | | |
| CPU utilization | | | |
| Memory utilization | | | |
| Number of VMs/containers/instances | | | |
| Response time or job completion time | | | |
| Throughput | | | |
| Estimated operating cost | | | |

   - Charts (latency vs load, containers vs queue length, CPU/memory over time), scaling log, discussion: how resources respond, automatic vs manual, release on scale-in, bottlenecks, workload vs cost.
5. **Operational feasibility (3.4)** - >=2 scenarios (one update/change): what you did, evidence, effect on availability/reliability/security/cost.
6. **Economics validation (3.5)** - estimate vs measured table; provider view (infra cost, opex, pricing, revenue at each load, utilisation/profit); customer view (cost per user/VM/job, benefit, low vs peak cost, saving vs alternative). Explain deltas.
7. **Results of the tool itself** - S1/S2/S3 saving % and performance risk % on the 40-VM fleet (the Assignment 1 goal: >=20% saving, <=2% risk).
8. **Limitations, lessons, future work.**
9. **Appendix** - how to run, repo structure, raw files in `results/`.
