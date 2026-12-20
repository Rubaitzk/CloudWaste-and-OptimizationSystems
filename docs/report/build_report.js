// Builds docs/report/CloudWaste_Deliverable3_Report.docx (SE-315 Deliverable 3). Run: node docs/report/build_report.js
// Every number below is copied from a generated doc or results file named in the text. Do not edit numbers by hand.
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType, ImageRun, Table, TableRow, TableCell, WidthType,
  ShadingType, BorderStyle, PageBreak, TableOfContents, LevelFormat, Footer, PageNumber, Header,
} = require("docx");

const ROOT = path.resolve(__dirname, "..", "..");
const FONT = "Arial";
const INK = "14201C", MUTED = "5B6B65", GREEN = "0E6B48";
const PAGE_W = 9026; // A4 width 11906 minus 2 x 1440 margins (DXA)

const P = (text, opts = {}) => new Paragraph({ spacing: { after: 120, line: 290 }, ...opts.p,
  children: (Array.isArray(text) ? text : [text]).map((t) => (typeof t === "string" ? new TextRun({ text: t, font: FONT, size: 22, ...opts.r }) : t)) });
const B = (t) => new TextRun({ text: t, font: FONT, size: 22, bold: true });
const H1 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(t)] });
const H2 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(t)] });
const H3 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_3, children: [new TextRun(t)] });
const bullet = (t) => new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 60, line: 280 },
  children: (Array.isArray(t) ? t : [t]).map((x) => (typeof x === "string" ? new TextRun({ text: x, font: FONT, size: 22 }) : x)) });
const caption = (t) => new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 220 },
  children: [new TextRun({ text: t, font: FONT, size: 18, italics: true, color: MUTED })] });

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}
function img(rel, widthPx = 600, cap) {
  const file = path.join(ROOT, rel);
  const { w, h } = pngSize(file);
  const height = Math.round((widthPx * h) / w);
  const maxH = 820;
  const scale = height > maxH ? maxH / height : 1;
  return [new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 80, after: 60 }, keepNext: !!cap,
    children: [new ImageRun({ type: "png", data: fs.readFileSync(file), transformation: { width: Math.round(widthPx * scale), height: Math.round(height * scale) } })] }),
    ...(cap ? [caption(cap)] : [])];
}

const border = { style: BorderStyle.SINGLE, size: 4, color: "B8C3BE" };
function table(headers, rows, widths, opts = {}) {
  const total = widths.reduce((a, b) => a + b, 0);
  const cell = (t, i, head, isTotal) => new TableCell({
    width: { size: widths[i], type: WidthType.DXA },
    shading: head ? { type: ShadingType.CLEAR, fill: "E9EFEC", color: "auto" } : undefined,
    borders: { top: isTotal ? { style: BorderStyle.DOUBLE, size: 6, color: INK } : border, bottom: border, left: border, right: border },
    margins: { top: 60, bottom: 60, left: 90, right: 90 },
    children: [new Paragraph({ alignment: i > 0 && opts.numeric ? AlignmentType.RIGHT : AlignmentType.LEFT,
      children: [new TextRun({ text: String(t), font: FONT, size: 18, bold: head || isTotal })] })],
  });
  return new Table({
    width: { size: total, type: WidthType.DXA }, columnWidths: widths,
    rows: [new TableRow({ tableHeader: true, children: headers.map((h, i) => cell(h, i, true)) }),
      ...rows.map((r, ri) => new TableRow({ children: r.map((c, i) => cell(c, i, false, opts.totalLast && ri === rows.length - 1)) }))],
  });
}
const gap = () => new Paragraph({ spacing: { after: 120 }, children: [] });
const pageBreak = () => new Paragraph({ children: [new PageBreak()] });

// ---------------------------------------------------------------- content
const body = [];
// Title page
body.push(new Paragraph({ spacing: { before: 2400, after: 200 }, children: [new TextRun({ text: "SE-315 Cloud Computing", font: FONT, size: 26, color: MUTED })] }));
body.push(new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "Cloud Resource Waste Detection and Optimization System", font: FONT, size: 48, bold: true, color: INK })] }));
body.push(new Paragraph({ spacing: { after: 600 }, children: [new TextRun({ text: "Final Project Deliverable 3 - Cloud Solution Implementation and Demonstration (Track A: Solutions for Cloud - Cloud Resource Management)", font: FONT, size: 26, color: INK })] }));
for (const line of ["Group members: [names and IDs]", "Instructor: [name]", "Submission date: [date]", "Repository: [GitHub URL]"])
  body.push(P(line, { r: { color: MUTED } }));
body.push(pageBreak());
body.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun("Contents")] }));
body.push(new TableOfContents("Contents", { hyperlink: true, headingStyleRange: "1-2" }));
body.push(P("(Right-click the table and choose Update Field in Word to refresh page numbers.)", { r: { color: MUTED, size: 18 } }));
body.push(pageBreak());

// 1 Overview
body.push(H1("1. Overview"));
body.push(P("Organisations rent virtual machines (VMs) in the cloud and pay by the hour, and many of those machines are idle or much larger than their work needs. Our project is a hosted, multi-tenant service that finds this waste and recommends how to remove it safely. A collector sends each VM's CPU and memory utilisation every 5 minutes; the service classifies every VM as idle, over-provisioned, under-provisioned or right-sized, prices the waste, and compares three strategies - S1 threshold right-sizing (one size down with a p99 guard), S2 percentile right-sizing (p95 demand plus 20 % headroom) and S3 scheduled shutdown of dev/test VMs at nights and weekends. A what-if re-simulates the fleet with the recommended sizes and reports cost and performance risk before anything is changed. The service is advisory only: it never modifies a customer's VMs."));
body.push(P(["This is a ", B("Track A (Solutions for Cloud) - Cloud Resource Management"), " project: it monitors and optimises cloud resources, and its own implementation also demonstrates container deployment, orchestration and scaling with Docker, and load balancing. Everything was implemented, run and measured on the team's laptop with Docker Compose; commercial costs are estimated from published AWS prices, as the brief allows."]));
body.push(H2("1.1 What was delivered"));
for (const t of [
  "A working multi-tenant service: nginx load balancer, ingestion API (2-6 replicas), Redis job queue with reliable delivery, analysis workers (1-10 replicas), PostgreSQL with row-level security, and two user interfaces (the original Streamlit dashboard and a new React web app).",
  "A deterministic VM demand simulator, so that a what-if is a real re-simulation and every experiment can be repeated exactly.",
  "Automatic scaling implementing the Assignment 2 policies, Prometheus/Grafana monitoring, and a browser-based load control room.",
  "Experiments for Low, Normal and Peak demand, five operational scenarios, and an economic validation of the Assignment 2 model with current AWS prices.",
  "Source code, configuration, tests (44 automated tests) and every raw result file in the repository.",
]) body.push(bullet(t));

// 2 System demonstration
body.push(pageBreak());
body.push(H1("2. Working system (brief 3.1)"));
body.push(H2("2.1 Architecture as built"));
body.push(P("Figure 1 shows the system that runs during the demonstration. Each box is a separate container (except the two host-run helpers); the AWS service it stands in for in the Assignment 2 design is written underneath."));
body.push(...img("docs/figures/diagram_architecture.png", 610, "Figure 1. Architecture as built, with the AWS service each component stands in for"));
body.push(table(["Component", "Role", "Technology here", "AWS design"], [
  ["Load balancer", "Spreads requests over API replicas, retries a failed one", "nginx, Docker DNS re-resolution", "Application Load Balancer"],
  ["Ingestion API", "Authenticates tenants, stores samples, queues analysis, serves the web app", "FastAPI, 2-6 containers", "ECS service on EC2"],
  ["Job queue", "Reliable hand-over of analysis jobs (processing lists, heartbeats, dead-letter)", "Redis 7", "Amazon SQS + DLQ"],
  ["Workers", "Classify VMs, plan S1/S2/S3, re-simulate what-ifs, roll-ups, alerts", "Python, 1-10 containers", "ECS service"],
  ["Database", "Daily partitions, hourly roll-ups, row-level security per tenant", "PostgreSQL 16", "RDS PostgreSQL Multi-AZ"],
  ["User interfaces", "Customer workspace and under-the-hood views; original dashboard", "React (served by nginx), Streamlit", "ECS dashboard service"],
  ["Monitoring and scaling", "Metrics, dashboards, automatic scaling decisions", "Prometheus, Grafana, host autoscaler", "CloudWatch, Application Auto Scaling"],
], [1700, 3000, 2300, 2026]));
body.push(gap());
body.push(H2("2.2 How the components interact"));
body.push(...img("docs/figures/diagram_dataflow.png", 610, "Figure 2. One batch of samples, from collection to the recommendation on screen"));
body.push(P("A collector posts a batch of samples with its tenant API key (stored only as a hash). The API writes the samples into the day's partition and puts an analysis job on the Redis queue (at most one per tenant per minute). A worker moves the job atomically into its own processing list, aggregates 14 days of samples in SQL, classifies each VM, plans the three strategies and stores findings and recommendations. Every query a tenant makes runs as a restricted database role with the tenant's id set first, so PostgreSQL's row-level security hides every other tenant's rows. A what-if re-runs the simulated demand on the new sizes. The web app reads the results through the API."));
body.push(H2("2.3 Major functionality in the web app"));
body.push(P("Because there are no real customers, anyone can create a demo company on the welcome page: the simulator generates a fleet with 14 days of history (a 40-VM fleet is ready in about 9 seconds) and the analysis runs immediately."));
body.push(...img("docs/evidence/web/welcome.png", 600, "Figure 3. Welcome page: create a demo company or sign in"));
body.push(...img("docs/evidence/web/overview.png", 600, "Figure 4. Overview: spend, waste, achievable saving next to its risk, classification ledger"));
body.push(...img("docs/evidence/web/vms_web-prod-01.png", 600, "Figure 5. VM detail: why the VM got its label, hourly utilisation from roll-ups, and what each strategy would do"));
body.push(...img("docs/evidence/web/sandbox.png", 600, "Figure 6. Savings sandbox: every threshold and strategy can be changed and the saving and risk are recalculated in about 0.3 s"));
body.push(P("Other screens: what-if runs (before and after at the same scale), price analytics (AWS prices for 42 instance sizes, published 19 Dec 2026), usage and invoice (Table 14 plans), settings (users and roles, API key rotation, export, company deletion), and the under-the-hood views shown in sections 3 and 4. Roles gate actions: viewer reads, analyst runs what-ifs and exports, billing sees invoices, admin manages."));
body.push(H2("2.4 Design versus implementation"));
body.push(table(["Area", "Assignment 2 design", "Implementation", "Consequence"], [
  ["Hosting", "ECS on EC2, two Availability Zones", "Docker Compose on one laptop", "No real multi-AZ failover; costs estimated from AWS prices"],
  ["Queue", "Amazon SQS + DLQ", "Redis lists with processing lists, heartbeats, Lua reaper, dead-letter list", "Same at-least-once delivery; 0 jobs lost when a worker was killed"],
  ["Database", "RDS Multi-AZ, replica at Peak", "One PostgreSQL container", "Single point of failure (shown in section 5)"],
  ["Autoscaling", "ECS service scaling + ASG", "Host autoscaler with the Table 11 policies, docker compose --scale", "Container scale-out in seconds; EC2 node start-up not demonstrated"],
  ["Monitoring", "CloudWatch", "Prometheus + Grafana + docker-stats exporter", "cAdvisor cannot see containers on Docker Desktop; exporter used instead"],
  ["Dashboard", "ECS dashboard tasks, 2-30", "One Streamlit container plus the React app", "Dashboard memory per session measured at 0.27 MB, not 0.4 GB"],
  ["What-if", "Re-run the simulation", "Deterministic demand model, re-simulation plus replay cross-check", "As designed"],
], [1400, 2200, 2900, 2526]));

// 3 Deployment and resources
body.push(pageBreak());
body.push(H1("3. Cloud deployment and resource management (brief 3.2)"));
body.push(P("The system is deployed with one command (python tasks.py demo), which builds the images, starts the containers, starts the host control service and creates a demo company. Resource limits are set in docker-compose.yml and mirror the design. The host gives Docker 8 vCPUs and 7.63 GiB (results/machine_spec.json)."));
body.push(table(["Component", "Copies", "Limit each", "AWS equivalent", "Estimated $/month"], [
  ["Load balancer (nginx)", "1", "0.5 vCPU / 128 MB", "Application Load Balancer + 2 LCU", "28.11"],
  ["Ingestion API", "2-6", "0.5 vCPU / 0.5 GB", "ECS tasks on m5.large ($0.096/h)", "shared nodes"],
  ["Workers", "1-10", "0.5 vCPU / 2 GB", "ECS tasks on m5.large", "shared nodes"],
  ["Dashboard", "1", "0.25 vCPU / 2 GB", "ECS task on m5.large", "shared nodes"],
  ["Application nodes (memory rule, min 2)", "2.0-5.0", "6.8 GB usable per node", "EC2 m5.large", "140.16-350.40"],
  ["Database", "1", "2 vCPU / 2 GB", "RDS PostgreSQL (t3.medium to m5.xlarge Multi-AZ)", "52.56-649.70"],
  ["Queue", "1", "0.5 vCPU / 256 MB", "Amazon SQS", "within free tier"],
], [2200, 900, 1700, 2600, 1626]));
body.push(P("Prices are AWS us-east-1 on-demand list prices, re-checked against AWS's published price data on 21 Dec 2026 (results/prices/aws_price_check_2026-12-21.csv); all Appendix C prices were unchanged. The full cost per scenario is in section 6.", { r: { size: 20, color: MUTED } }));
body.push(...img("docs/evidence/web/architecture.png", 600, "Figure 7. Architecture view in the web app: live replica counts, queue, request rate, resource and cost table"));

// 4 Workload and elasticity
body.push(pageBreak());
body.push(H1("4. Workload and elasticity experiment (brief 3.3)"));
body.push(H2("4.1 Method"));
for (const t of [
  "Scenario sizes from Assignment 2 Table 10, not reduced: Low 350 VMs and 8 users, Normal 1,500 VMs and 32 users, Peak 5,000 VMs and 120 users.",
  "Time compression: one 5-minute collector tick is replayed every 5 seconds (60x). Autoscaler policy times are divided by 10.",
  "Each scenario: 150 s at the scenario load (measured) followed by 150 s idle (to observe scale-in). Three repetitions with the autoscaler; one run with a deliberately mismatched fixed layout.",
  "An availability probe called /health four times per second during every run. Metrics were sampled every 5 s from docker stats, Redis and the job log, and exported from Prometheus.",
  "Load generator: experiments/ramp.py on the same laptop as the system (they share the 8 vCPUs).",
]) body.push(bullet(t));
body.push(H2("4.2 Results"));
body.push(table(["Performance metric", "Low demand", "Normal demand", "Peak demand"], [
  ["Number of users / jobs", "350 VMs, 8 users; 60 jobs", "1,500 VMs, 32 users; 269 jobs", "5,000 VMs, 120 users; 975 jobs"],
  ["Requests or jobs processed", "213 requests; 10,650 samples", "911 requests; 45,550 samples", "3,018 requests; 150,900 samples"],
  ["CPU utilisation", "0.14 cores; API 3.5 % of limit", "0.41 cores; API 7.5 %", "3.35 cores; API 37.4 %"],
  ["Memory utilisation", "1,305 MB", "1,346 MB", "1,794 MB"],
  ["Number of containers", "API 2, workers 1", "API 2, workers 1", "API 2, workers 4.8 mean / 8 max"],
  ["Response / job completion time", "ingest p95 71.6 ms; job 274 ms", "65.6 ms; 285 ms", "143.4 ms; 753 ms"],
  ["Throughput", "96.8 samples/s; 10.9 jobs/min", "414.1 samples/s; 48.8 jobs/min", "1,497.5 samples/s; 176.9 jobs/min"],
  ["Estimated operating cost", "$610 / month", "$1,283 / month", "$2,461 / month"],
], [2300, 2240, 2240, 2246]));
body.push(P("Medians of three autoscaled runs (ranges in docs/evidence/table_3_3.md). Errors: 0 in all 12 runs; failed probe requests: 0 in all 12 runs.", { r: { size: 20, color: MUTED } }));
body.push(...img("docs/figures/ramp_timeline.png", 560, "Figure 8. Continuous low-normal-peak-normal-low run with the autoscaler: containers, queue, latency and cost-rate"));
body.push(...img("docs/figures/scenario_queue.png", 480, "Figure 9. Maximum queue length: fixed layouts against autoscaled (median and range)"));
body.push(H2("4.3 Discussion"));
for (const t of [
  ["How resources respond: ", "the worker tier carries the load. Jobs per minute grew 16x from Low to Peak and the autoscaler added workers about 16 s after a breach (median, threshold to a new worker serving). The API reached only 37 % of its CPU limit at the design Peak, so it stayed at its minimum of 2; it scaled 2 to 4 only in a 150x stress run."],
  ["Automatic or manual: ", "scaling is automatic (autoscaler/autoscaler.py, Table 11 policies) and can also be driven by hand from the control room. A fixed Peak layout under Low load used 1.84 times the needed node-hours; a fixed Low layout under Peak load built a 493-job queue."],
  ["Releasing resources: ", "replicas are removed one at a time after the queue has been empty (worker) or CPU low (API) for the policy period, with 0 failed requests during scale-in."],
  ["Bottlenecks: ", "the analysis workers at Peak (queue up to 166 jobs), the laptop CPU shared with the load generator, the dashboard's 0.25 vCPU (page loads 4-6 s) and the single PostgreSQL node."],
  ["Workload, performance and cost: ", "latency stayed flat from Low to Normal (p95 66-72 ms) and doubled at Peak; cost per monitored VM fell from $1.74 to $0.49 because fixed costs are shared by more VMs."],
]) body.push(bullet([B(t[0]), new TextRun({ text: t[1], font: FONT, size: 22 })]));
body.push(P(["Against the Assignment 2 Table 12 targets, the continuous ramp was under-provisioned ", B("1.9 %"), " of the time (target under 2 %), had an over-provisioning ratio of ", B("1.26"), " (target 1.3 or lower), and its compute cost was ", B("28.1 %"), " lower than a layout fixed at peak size (the design hoped for at least 50 %). Container scale-out took seconds; the design's 5-minute target for new EC2 capacity was not tested because no EC2 nodes were started."]));
body.push(...img("docs/evidence/web/control-room.png", 600, "Figure 10. Load control room during a Peak run: live containers, queue, latency, cost-rate and autoscaler decisions"));

// 5 Operational feasibility
body.push(pageBreak());
body.push(H1("5. Operational feasibility (brief 3.4)"));
body.push(table(["Scenario", "What we did", "Result (evidence)"], [
  ["Failed container (API)", "docker kill one of two API replicas while a probe ran", "0 of 206 probe requests failed; replica restored (results/ops_kill_api_*.json)"],
  ["Failed worker mid-job", "docker kill a worker while it processed a job, 12 jobs queued", "12 of 12 jobs completed, 0 lost; the killed job finished on another worker on attempt 2 (results/worker_kill_*.json)"],
  ["Software update (required)", "Rolling update v1.0 to v1.1 (S2 headroom 1.20 to 1.25), one container at a time, then rollback", "0 of 853 probe requests failed; update 30.4 s, rollback 31.2 s; S2 advice for a 40-VM tenant changed from 12 VMs / $1,752 to 10 VMs / $1,471.68 and back (results/ops_rolling_update_*.json)"],
  ["Backup and recovery", "pg_dump of the live database, restore into a scratch database", "Backup 28.1 s (125 MB), restore 58.0 s, all row counts match (results/ops_backup_restore_*.json)"],
  ["Database restart", "docker compose restart postgres", "Database path back after 1.4 s; 1 of 214 probe requests failed (results/ops_postgres_restart_*.json)"],
  ["Adding and removing compute", "Autoscaler during the ramp and stress runs", "49 scale-out and 18 scale-in actions over all runs to date, 0 failed probes during scale-in (results/scaling_events.csv)"],
], [1900, 2900, 4226]));
body.push(gap());
for (const t of [
  ["Availability: ", "stateless tiers (API, workers) survive the loss of a copy because nginx retries another replica and jobs are re-delivered; the single database is the remaining weak point - the design's Multi-AZ RDS would remove it."],
  ["Reliability: ", "the reliable queue turns a worker crash into a delay, never a lost analysis; updates replace one container at a time and drain in-flight work on SIGTERM."],
  ["Security: ", "keys are stored hashed and can be rotated (other replicas accept an old key for at most 30 s); backups contain every tenant's data and must be encrypted at rest; the control room needs the operator token and only works on the host."],
  ["Operating cost: ", "each extra replica during an update costs one container for about 8 s; Multi-AZ would double the database line (from $129.94 to $259.88 per month at the Normal layout)."],
]) body.push(bullet([B(t[0]), new TextRun({ text: t[1], font: FONT, size: 22 })]));

// 6 Economics
body.push(pageBreak());
body.push(H1("6. Economic and revenue model validation (brief 3.5)"));
body.push(P("Measured container counts were mapped to EC2 nodes with the Assignment 2 memory rule (6.8 GB usable per m5.large, at least two nodes) and priced with AWS list prices re-checked on 21 Dec 2026. Database instance, network and staff hours cannot be measured on a laptop and remain design inputs. One cost line was missing from the design: AWS has charged $0.005 per public IPv4 address-hour since February 2024, about $14.60 a month for the load balancer and two NAT gateways (included below). Source: docs/ECONOMICS_VALIDATION.md."));
body.push(H2("6.1 Provider perspective"));
body.push(table(["Scenario", "Design total $/month", "Measured-resource total", "Revenue (Table 15)", "Margin design -> measured"], [
  ["Low (350 VMs)", "610.41", "610.41 + 14.60 IPv4", "1,005.00", "39.3 % -> 37.8 %"],
  ["Normal (1,500 VMs)", "1,319.57", "1,282.77 + 14.60", "3,978.00", "66.8 % -> 67.4 %"],
  ["Peak (5,000 VMs)", "2,681.52", "2,460.77 + 14.60", "12,850.00", "79.1 % -> 80.7 %"],
], [1700, 1700, 2000, 1700, 1926], { numeric: true }));
body.push(gap());
body.push(table(["Unit economics", "Low", "Normal", "Peak"], [
  ["Cost per monitored VM: design (Table 16)", "$1.75", "$0.88", "$0.54"],
  ["Cost per monitored VM: measured", "$1.79", "$0.86", "$0.50"],
  ["Cost per 1,000 samples: design / measured", "$0.202 / $0.207", "$0.102 / $0.100", "$0.062 / $0.057"],
  ["Provider cost per processed job (measured job rate)", "$0.0786", "$0.0364", "$0.0192"],
  ["Break-even monitored VMs: design / measured", "226 / 232", "467 / 458", "894 / 813"],
  ["Payback of the $4,415 launch cost: design / measured", "11.2 / 11.6 months", "1.7 / 1.6 months", "0.4 / 0.4 months"],
], [3600, 1800, 1800, 1826]));
body.push(P("Revenue was recomputed from the Table 15 plan mix with the implemented billing code and matches the design exactly at all three levels. The Peak difference comes from compute: the measured layout fits the two-node minimum, while the design assumed 5 nodes, largely for dashboard memory (0.4 GB per session assumed; 0.27 MB per additional session measured). Table 12's target of at most $0.50 per VM at Normal is not met by either the design ($0.88) or the measurement ($0.86): fixed costs dominate, and about 2,595 monitored VMs would be needed at the Normal layout. Staff time stays at the design's imputed hours; the measured hands-on operating time for the whole experiment programme was 2.9 hours on 20 Dec 2026, almost all scripted."));
body.push(...img("docs/figures/econ_cost_stack.png", 520, "Figure 11. Monthly cost stack per scenario: design estimate against measured resources"));
body.push(H2("6.2 Customer perspective"));
body.push(table(["Fleet and strategy (measured, 10 seeds)", "Saving %", "Gross saving $/month", "Service cost $/month", "Net benefit $/month"], [
  ["40-VM Assignment 1 fleet ($6,447.36), S1 + S3", "25.50", "1,644.01", "100.00", "1,544.01"],
  ["40-VM fleet, S2 + S3", "30.90", "1,992.43", "100.00", "1,892.43"],
  ["40-VM fleet, cautious case", "10.00", "644.74", "100.00", "544.74"],
  ["50-VM example customer ($8,050), S1 + S3", "25.50", "2,053", "125.00", "1,928"],
], [3400, 1000, 1500, 1500, 1626], { numeric: true }));
body.push(gap());
body.push(P("The subscription is 1.55 % of the 40-VM bill, so the service pays for itself above a 1.55 % saving; billing follows the number of monitored VMs, so a customer pays less in a month when their fleet is smaller. Against the alternatives for the 50-VM customer (Assignment 2 Table 18, recalculated): doing nothing leaves about $2,334 a month of waste; a monthly spreadsheet review costs about $400 a month; an in-house tool costs about $3,750 once plus $222 a month; AWS Compute Optimizer is free (enhanced metrics about $0.25 per VM-month, checked 21 Dec 2026) but covers rightsizing only. If it matched our rightsizing-only S2 (20.00 %), our S2 + S3 (30.90 %) would still save 10.90 points more - $878 a month on this bill - for the $125 fee."));
body.push(...img("docs/figures/econ_customer_benefit.png", 470, "Figure 12. Customer net benefit against saving percentage, with the measured strategies marked"));

// 7 Tool result
body.push(pageBreak());
body.push(H1("7. Results of the tool itself"));
body.push(P("The Assignment 1 goal was at least 20 % simulated cost reduction with at most 2 % performance risk. The strategies were evaluated on the Assignment 1 fleet (40 VMs: 16 m5.large, 14 m5.xlarge, 8 m5.2xlarge, 2 m5.4xlarge) with 10 random seeds, 14 days of 5-minute samples each (docs/RESULTS_STRATEGIES.md)."));
body.push(table(["Strategy", "Saving % (mean +/- sd)", "Risk % (mean)", "Goal on every seed"], [
  ["S1 threshold (one size down, guarded)", "13.48 +/- 3.67", "0.41", "No"],
  ["S2 percentile (p95 + 20 %)", "20.00 +/- 4.47", "0.51", "No (6 of 10 seeds below 20 %)"],
  ["S3 schedule (dev/test off-hours)", "14.19 +/- 5.18", "0.00", "No"],
  ["S1 + S3", "25.50 +/- 3.62", "0.48", "Yes"],
  ["S2 + S3", "30.90 +/- 4.92", "0.61", "Yes"],
], [3300, 2000, 1500, 2226]));
body.push(P("No thresholds were tuned. Measuring the same plans on the following 14 days, which the planner never saw, gave the same savings and risk within 0.02 points."));

// 8 Limitations
body.push(H1("8. Limitations and future work"));
for (const t of [
  "Single laptop: the load generator and the system share 8 vCPUs; there is no real network latency or egress.",
  "Time compression (60x load, 10x policy times); EC2 node start-up times are not measured.",
  "Synthetic, deterministic workload - there are no real customers; every result is labelled as simulated where it applies.",
  "One PostgreSQL container; Multi-AZ failover is not demonstrated.",
  "Dashboard page load is 4-6 s on 0.25 vCPU (target 3 s); scaling the dashboard on CPU rather than memory is the fix.",
  "Future work: backlog-proportional scaling steps, WAL archiving for a 5-minute recovery point, an optional deployment on one cloud VM (Stage 9).",
]) body.push(bullet(t));

// Appendix
body.push(H1("Appendix A. How to run"));
for (const t of ["Copy .env.example to .env and set the secrets.", "python tasks.py demo - builds the web app and images, starts all containers and the control service, creates a demo company and opens the web app (http://localhost:8080; this laptop uses port 8081).",
  "python -m pytest -q tests - 44 automated tests (unit and integration).", "python experiments/run_all.py --reps 3 --ramp - repeats the experiments; python economics/validate.py - repeats the economics.",
  "Raw evidence: results/ (summary.csv, scaling_events.csv, probe and ops files); index of every evidence file: docs/EVIDENCE_INDEX.md."]) body.push(bullet(t));
body.push(H1("Appendix B. Project tour (web app)"));
body.push(...img("docs/evidence/web/tour.png", 330, "Figure 13. The project tour page summarises every stage with its measured result"));

// ---------------------------------------------------------------- document
const doc = new Document({
  creator: "CloudWaste project team", title: "CloudWaste - SE-315 Deliverable 3", description: "Cloud Solution Implementation and Demonstration",
  styles: {
    default: { document: { run: { font: FONT, size: 22, color: INK } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 34, bold: true, color: INK }, paragraph: { spacing: { before: 360, after: 160 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 26, bold: true, color: GREEN }, paragraph: { spacing: { before: 260, after: 120 }, keepNext: true, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 23, bold: true, color: INK }, paragraph: { spacing: { before: 200, after: 100 }, keepNext: true, outlineLevel: 2 } },
    ],
  },
  numbering: { config: [{ reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] }] },
  features: { updateFields: true },
  sections: [{
    properties: { page: { margin: { top: 1300, bottom: 1300, left: 1440, right: 1440 } } },
    headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [new TextRun({ text: "CloudWaste - SE-315 Deliverable 3", font: FONT, size: 16, color: MUTED })] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: ["Page ", PageNumber.CURRENT, " of ", PageNumber.TOTAL_PAGES], font: FONT, size: 16, color: MUTED })] })] }) },
    children: body,
  }],
});

const out = path.join(__dirname, "CloudWaste_Deliverable3_Report.docx");
Packer.toBuffer(doc).then((buf) => { fs.writeFileSync(out, buf); console.log("wrote " + out); });
