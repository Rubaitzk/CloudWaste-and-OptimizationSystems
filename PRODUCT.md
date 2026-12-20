# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- **Customer (tenant) users** - FinOps / platform engineers and team leads at a company that rents cloud VMs. They sign in to
  see which VMs waste money, what each savings strategy would save, at what performance risk, and what the service costs
  them. Roles: viewer (read), analyst (what-if, exports), billing (usage and invoice), admin (everything, users, keys).
- **Examiners and the student team (SE-315 Deliverable 3)** - during a ~10-minute live demo on the team's laptop they need
  to see the whole system working: architecture, data flow, multi-tenancy, load from Low to Peak, autoscaling, failures and
  updates, costs. They reach the "under the hood" side, usually guided by a presenter.
- There are no real customers: every tenant, fleet and sample is synthetic and must be labelled as simulated.

## Product Purpose
A hosted, multi-tenant, advisory-only service that finds wasted spend in a customer's VM fleet and recommends how to cut it
safely. A collector sends CPU/memory samples every 5 minutes; workers classify each VM (idle, over-provisioned,
under-provisioned, right-sized), price the waste, plan three strategies - S1 threshold (one size down, p99 guard), S2
percentile (p95 + 20 % headroom), S3 schedule (stop dev/test VMs nights and weekends) - and re-simulate the fleet with the
new sizes (what-if). It never changes a customer's VMs. Success: a customer understands in minutes how much they can save
and how risky it is; an examiner sees every design claim demonstrated with real measurements.

## Positioning
The what-if is a re-simulation of uncapped demand with a deterministic demand model, not arithmetic on capped utilisation
samples, so it shows saturation a naive calculator hides. Every number shown traces to a measured run in `results/`.

## Operating Context
- Runs locally with Docker Compose on one Windows laptop (8 vCPU / 7.6 GB for Docker); demo venue is that laptop.
- Stack today: nginx -> FastAPI api (2-6 replicas) -> Redis reliable queue -> Python workers (1-10) -> PostgreSQL 16
  (RLS, partitions, hourly roll-ups); Streamlit dashboard; host-run autoscaler; Prometheus + Grafana.
- Evidence and docs: `results/`, `docs/EXPERIMENT_RESULTS.md`, `docs/ECONOMICS_VALIDATION.md`, `docs/RESULTS_STRATEGIES.md`.

## Capabilities and Constraints
- Confirmed functions: tenant creation, API keys (hashed, rotation), users and roles, ingest, findings, S1/S2/S3,
  re-simulated what-if, alerts (collector silent, new waste), usage metering + Table 14 invoice, CSV/ZIP export, PDF report,
  tenant delete with confirmation token, per-tenant rate limit, reliable queue, autoscaling, Prometheus metrics.
- New web front end (decided 2026-12-21): a separate modern front end served behind nginx, talking to the existing API;
  the Streamlit dashboard stays as the original implementation. Architecture (nginx -> api -> redis -> worker -> postgres)
  must not change; the service stays advisory only.
- Pricing plans (Assignment 2 Table 14): Community free <= 5 VMs / 5 runs; Starter $59 flat <= 25 VMs / 20 runs; Growth
  $2.50/VM 26-100 / 30 runs; Enterprise $2.00/VM > 100 / 50 runs; extra run $0.50.
- AWS prices in `economics/cost_model.py` are Appendix C list prices; online re-verification is pending.
- Open: whether live load/scaling controls may be triggered from the browser (they drive Docker on the host).

## Brand Commitments
- Name: "CloudWaste" / "Cloud Resource Waste Detection & Optimization System". No logo, palette or typeface committed yet.
- Standing preference (owner, 2026-12-21, direction round): the familiar category layout (side navigation, KPI row,
  charts, tables) executed at the craft level of Stripe Dashboard, Linear, Vercel/Railway and Datadog/Grafana Cloud - but
  it must not look generic or AI-made. Tone delegated to the designer and set to "financial report": precise tabular
  figures, ruled tables, strong hierarchy, colour only where it carries meaning; the under-the-hood views carry a live,
  technical register inside the same system.
- Theme: light by default (projector/shared screen), with a dark-mode toggle.

## Evidence on Hand
- Strategy results (10 seeds): S1+S3 25.50 % saving / 0.48 % risk; S2+S3 30.90 % / 0.61 % (`docs/RESULTS_STRATEGIES.md`).
- Scenario runs Low/Normal/Peak, elasticity ramp, ops scenarios, dashboard sessions (`results/`, `docs/figures/`).
- Economics: estimate vs measured, unit costs, customer net benefit (`docs/ECONOMICS_VALIDATION.md`).
- No real customers, testimonials, logos or production traffic - never fabricate them.

## Product Principles
1. Every number is real or labelled: measured, estimated from list prices, or simulated - never presented ambiguously.
2. Show savings and risk together; a saving without its risk is not shown.
3. Advisory only: recommend and simulate, never act on a customer's infrastructure.
4. Make the system legible: a visitor can see where data goes and what each component does.

## Accessibility & Inclusion
No specific requirement stated; target WCAG 2.2 AA for the new front end.
