# CloudWaste web app - plan (for review, nothing built yet)

Status: confirmed by the owner, 2026-12-21. Product facts: `PRODUCT.md`. Design decisions so far: the
familiar SaaS layout, executed at Stripe / Linear / Vercel / Datadog polish, "financial report" tone, light + dark.

## 1. The idea in one paragraph

We have no real customers, so the app lets anyone **become one**: create a pretend company, get a simulated fleet of
VMs that starts "reporting" immediately, and use the product the way a real customer would - see waste, play with the
savings settings and watch the numbers change instantly, run a what-if, check prices and the invoice. A second side,
**Under the hood**, is for the examiners: a live diagram of the system, a control room where you push the whole system
from Low to Peak load and watch it scale, and a guided tour of every project stage with its real results. The old
Streamlit dashboard stays as the original Stage 3 deliverable; the new app is added next to it.

## 2. Who uses it and what success looks like

| Visitor | Arrives | Must be able to | Success |
|---|---|---|---|
| Pretend customer (you, in the demo) | Sign-up page | Create a company, see where money is wasted, find a safe saving, understand the invoice | "I can save $X/month at Y% risk, and I see why" within 2 minutes |
| Examiner | Under the hood, guided by the presenter | See architecture, multi-tenancy, scaling under load, failures, costs, each stage's evidence | Every claim in the report is visible live or as a real result |

## 3. Screens

### Customer workspace
1. **Sign up / sign in** - "Create a demo company": name, fleet size (10-500 VMs), mix of sizes, share of dev/test,
   time zone, plan. The fleet is generated with the existing deterministic simulator (14 days of history) with a progress
   view; ready in under a minute. Sign in with username/password or API key. Every page carries a "simulated data" badge.
2. **Overview** - monthly spend, waste, possible saving and its risk, trend over the last 14 days, collector status,
   open alerts, top 5 opportunities. Headline numbers show their recent history.
3. **VMs** - sortable, filterable fleet table (class, size, env, owner, avg/p95 CPU, $/month, saving). A VM detail
   panel shows hourly utilisation from the roll-ups, *why* it got its label in plain words ("average 2.1 % < 5 % for 14
   days"), and what S1, S2 and S3 would each do to it.
4. **Savings sandbox** (signature interaction) - sliders and toggles for the rule thresholds (idle %, headroom,
   guard %), which strategies to apply, which environments; individual VMs can be pinned or excluded. Everything
   recalculates as you drag: total saving, risk, VMs changed, and a **saving-vs-risk curve** showing where your settings
   sit. "Confirm with a full what-if" re-simulates on the server and stores the run.
5. **What-if runs** - history; before/after drawn side by side at the same scale (cost, utilisation, risk, saturation),
   re-simulation vs replay cross-check.
6. **Price analytics** - AWS instance price explorer (verified current prices, dated), what each VM / the whole fleet
   would cost on other sizes, cost by size / environment / owner, the plan comparison (Community-Enterprise) with your
   invoice and a break-even calculator (how much saving pays for the service).
7. **Usage & billing** - plan, metered VMs, what-if runs, invoice preview; switch plan to see the effect.
8. **Alerts & settings** - alerts, users and roles, API key rotation, data export, delete company (with confirmation).

### Under the hood
9. **Architecture (live)** - the real system as an interactive diagram: nginx -> api x N -> Redis queue -> workers x N
   -> PostgreSQL -> apps, with live replica counts, queue length, request rate and health on each box. Click a box:
   what it does, its AWS equivalent, live metrics. **Tenant view**: your company's data highlighted flowing through the
   system, the row-level-security wall between tenants, and per-tenant usage (samples, jobs, storage).
10. **Load control room** - buttons for Low / Normal / Peak / full ramp; live charts of replicas, queue, latency,
    cost per hour; the autoscaler's decisions as a live table (rows update in place); availability probe; kill a
    worker or API copy and watch recovery. Works on the demo laptop only (it drives Docker on the host).
11. **Project tour** - the showcase: one section per stage (0-8, 10) in plain language with its diagram, the real
    charts and numbers from `results/`, and what was measured vs estimated. This is the "web page that shows everything".

## 4. What has to be built behind the screens

| Piece | Work |
|---|---|
| Front end | New React + TypeScript app (Vite), served by nginx at `/` (API stays at `/v1`); charts with a proven library; one design system (written to `DESIGN.md`). |
| API additions | Login for the web app (session token), self-service sign-up that generates the fleet as a background job, VM detail + hourly roll-ups, "why" explanations, sandbox recalculation endpoint (reuses `analysis.py` with custom settings), price catalogue, system status (replicas, queue, rates), per-tenant usage. Existing endpoints and roles are reused; all stay behind RLS. |
| Control service | Small host-run service (localhost only, admin token) that starts/stops the load generator and autoscaler and kills containers on request - the browser cannot drive Docker directly. |
| Real prices | Fetch current AWS on-demand prices from AWS's public price list (no account needed), store a dated snapshot, update `cost_model.py` where they differ, re-run the economics. |
| Tests | API tests for every new endpoint incl. tenant isolation; a browser smoke test of every screen; page-load measurement. |

The architecture (nginx -> api -> redis -> worker -> postgres) does not change; the app stays advisory only.

## 5. Look and feel (direction, not final pixels)

- Familiar layout: left navigation with two groups (your workspace / under the hood), top bar with company switcher,
  theme toggle and "simulated" badge.
- "Financial report" tone: figures in aligned tabular numerals, ruled tables, clear headings, colour only for meaning
  (saving, risk, critical, selected). Live views (architecture, control room) use the same system with a denser,
  technical register.
- Polish bar: Stripe Dashboard, Linear, Vercel/Railway, Datadog. Must not look generic or AI-made.
- Light by default, dark toggle; usable on a projector; WCAG 2.2 AA.

## 6. Order of work (each step ends with something you can see)

| Step | Delivers | Rough size |
|---|---|---|
| 1 | Real AWS prices + ops hours from logs; economics re-run | small |
| 2 | API additions + control service + tests | large |
| 3 | App shell, design system, sign-up, Overview, VMs | large |
| 4 | Savings sandbox, what-if, prices, billing, settings | large |
| 5 | Architecture live view, load control room, project tour | large |
| 6 | Polish, accessibility, browser tests, screenshots, design review | medium |
| 7 | Final assignment document (Word + PDF) with architecture diagrams and a chart per stage; demo script updated | medium |

Stage 9 (real cloud) stays out of scope: the demo runs on your laptop.

## 7. Decisions (owner, 2026-12-21)

1. Screen list confirmed: build all 11 screens in the order of work above.
2. Control room may start load and kill containers from the browser (laptop only, admin login).
3. The Streamlit dashboard keeps running alongside (port 8501) as the original Stage 3 deliverable.

## 8. Coverage of the Deliverable 3 brief (Track A - Cloud Resource Management; also Docker scaling/monitoring and load balancing)

| Brief section | Where it is shown | Gap to close |
|---|---|---|
| 3.1 Working system: workflow, role of each technology, component interaction, data storage/processing, design vs implementation, accessible during demo | Customer workspace + Architecture (live) + Project tour; runs on the laptop | Architecture page must show a "design vs implementation" toggle (AWS design vs what runs) |
| 3.2 Deployment and resource management: resources used, their configuration and their costs | Architecture page resource panel; report section 3 | **Add** a resource inventory (each container: image, replicas, CPU/memory limits, storage, AWS equivalent, $/month) generated from `docker-compose.yml` + live state |
| 3.3 Low / Normal / Peak table + explanations + screenshots/monitoring records | Load control room (live), Project tour (measured table and charts), `docs/EXPERIMENT_RESULTS.md` | Screenshots of Grafana/control room during runs (step 6) |
| 3.4 >= 2 operational scenarios incl. one update + implications | Control room (kill, recover), Project tour (rolling update, backup/restore results) | **Add** a "rolling update" button to the control room so the update is shown live, not only from results |
| 3.5 A Provider: consumption, compute/storage/network cost, opex, pricing, revenue under usage levels, utilisation/profit | Price analytics + Project tour economics; `docs/ECONOMICS_VALIDATION.md` | **Add** revenue computed with `billing.py` under plan mixes at Low/Normal/Peak (needs Assignment 2 Table 15) |
| 3.5 B Customer: cost of service, cost per user/request/job, benefit, low vs peak cost, saving vs an alternative | Billing + Price analytics + sandbox | **Add** cost per analysis job and per what-if run; **add** a priced comparison with alternatives (do nothing, spreadsheet, in-house tool, AWS Compute Optimizer / Trusted Advisor) with prices checked online |
| 3.5 Compare initial estimates with implementation-derived costs | `economics/validate.py` estimate-vs-measured table | AWS prices re-verified online (step 1) |
| 4 Evidence: prototype, source and config, deployment instructions | Repo, README, `python tasks.py demo` | Final document + demo script (step 7) |
