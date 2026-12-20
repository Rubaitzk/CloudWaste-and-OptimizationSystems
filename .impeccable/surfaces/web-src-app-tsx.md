---
version: 1
slug: "web-src-app-tsx"
primary_target: "web/src/App.tsx"
related_targets: []
---

# Surface brief - CloudWaste web app (web/)

Mode: Operate (customer workspace) with Read sections (project tour). Audience and job: PRODUCT.md. Plan and screen list:
docs/WEB_APP_PLAN.md (confirmed 2026-12-21). Light default, dark toggle. Code-led build.

## Direction contract

THESIS: A cloud-cost product that reads like a well-kept financial statement - the familiar SaaS shell (left navigation,
KPI row, charts, tables) executed with accounting discipline. It refuses the generic dashboard of white cards, grey text and
one blue accent: colour, rules and figures all carry meaning.

OWN-WORLD: Shell in deep spruce ink (#10302B) with a cool paper ground (#F4F6F5) and white working sheets ruled with hairlines;
figures in tabular lining numerals, right-aligned, negatives as minus with sign colour; savings in ledger green, risk in amber,
critical in brick red, data series in ink-blue and teal. One workhorse grotesk (Hanken Grotesk; chosen because its tabular figures keep punctuation tight) for everything; mono (Red Hat Mono) only for VM ids and
code. Flat surfaces, hairline rules, a double rule under every total - no glass, gradients or glows.

STORY: The visitor signs up as a pretend company, sees spend, waste and a safe saving with its risk within seconds, opens a VM
to read in plain words why it was flagged, drags the sandbox controls and watches saving and risk move together, then switches
to Under the hood to watch the system itself scale and recover.

FIRST VIEWPORT: Overview: left rail (workspace / under the hood groups, company switcher at the foot), top bar with page title,
simulated badge and theme toggle; a statement band of four figures (monthly spend, waste, achievable saving | risk, VMs) with
14-day history; below, the classification ledger table with double-ruled total on the left and top opportunities on the right;
primary action "Open savings sandbox".

FORM: canon (the category standard, the user's standing-exit choice in round 2 of seed:de1f615924f5a270), steer quoted: "this
look very ai slop, modrnize it in a way it doesnt look the same. adapt a certian tone ... make it look feasable to use and
understand easily while also not looking like simple ai made. human proficine". Craft bar: Stripe Dashboard, Linear,
Vercel/Railway, Datadog. Signature move: statement figures - every saving is paired with its risk as one ledger pair, totals carry
the accounting double rule, and the sandbox draws your settings as a marker on the saving-vs-risk curve.

FINISH: "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Constraints and open decisions
- React + TypeScript + Vite, served by nginx at `/`; API `/v1`, control `/control` (admin token, laptop only).
- Every number comes from the API (measured, simulated or estimated - labelled); no invented figures.
- WCAG 2.2 AA; keyboard reachable; projector-legible light theme.
