# Payment incident playground

This is a standalone synthetic database for evaluating a future RCA agent. The chat backend still connects to payment_copilot. There is no agent or production connector in this change. Merchant names match the P-Pay fixtures. Operational data, fees, locations and rates are simulator settings, not commercial terms.

## Generate or verify a day

From the repository root with Docker running and the existing backend dependencies installed, use PowerShell.

```powershell
docker compose up -d postgres
Set-Location backend
.\.venv\Scripts\python.exe rca/generate.py 2026-12-22
```

Use any date from 2000 through 2199. The script reads the local DATABASE_URL environment variable or the backend or root .env file. It uses the same PostgreSQL credentials and host with two fixed database names. It connects to postgres for database creation and payment_rca for all playground data. The initial account needs CREATEDB. The database shares PostgreSQL storage and resources with the chat application. A day currently uses roughly 630 MB plus temporary space and WAL. No database reset is needed.

- [generate.py](generate.py) creates the database and versioned schema once, locks concurrent generator runs, seeds the PostgreSQL random stream by date, and runs generation and validation in one transaction. If validation fails, that day's writes roll back.
- A completed date is checked again and its reports are recreated without inserting more records. Use a new date for another day. The schedule repeats so you can compare different populations at the same hour. Keep the scenario definitions and pricing version consistent when rechecking older dates.
- [fixture.sql](fixture.sql) and [scenarios.py](scenarios.py) define ephemeral injection settings. No incident ID or answer field is added to a payment. Report files are written locally after commit outside the RAG folders.
- [generate.sql](generate.sql) generates synthetic timestamps in bulk. It does not send requests to a payment service or replay requests in real time. TPS means requests created per second, not completions per second.

Every IST hour has 300 seconds at 50 TPS from :30:00 up to but excluding :35:00. Each of the other 300 eleven-second cycles has four seconds at 7 TPS and seven at 6 TPS. That gives 15,000 + 21,000 = 36,000 payments per hour and 864,000 per day. Completions, refunds and settlement due dates can cross midnight. Always filter on created_at for the request population. Set the SQL session time zone to Asia/Kolkata and use half-open intervals.

## What to query

| Relation | Purpose |
|---|---|
| merchant_details, merchant_config | 16 fictional businesses, KYC, settlement cycle, limits, timeout, retry policy, webhook, pricing plan |
| merchant_gateways, gateway_methods, merchant_routes | Allowed pairs and prioritized routes. A transaction references one route. Each merchant has two gateways for each method. |
| banks, tpap_apps, card_networks, gateways, payment_methods | Lookup names and method endpoints |
| pricing_plans, charge_slabs | Eight plan/method combinations. A GiST exclusion constraint prevents overlapping slabs. The four method-specific *_charges views expose the same normalized rules. |
| transactions, payment_details | Stored attempts and a joined search view including names, region, channel, SDK, VPA, bank, TPAP, card, identifiers, fees and timings |
| transaction_events, refunds, settlement_batches | Created and outcome events, example refunds, and daily estimated net settlement before refunds. This is a diagnostic fixture, not a financial ledger. |
| error_codes, services | Error categories, retryability and dependencies |
| elk_logs, apm_spans, trace_details | Simulated structured logs and request spans joined through transaction_id. trace_details exposes trace_id, service, dependency timing, HTTP status and log evidence. |
| api_metrics | Per-minute requests, failures, pending counts and latency percentiles by method, gateway and issuer |
| system_health | One sample per minute per service with CPU, memory, pool, queue, probe and incident-specific readings |

ELK and APM are simulated PostgreSQL records. There is no Elasticsearch cluster or live APM server. Every injected symptom and every unsuccessful payment has a span and a log, along with a sample of normal payments. Use transactions or api_metrics as the denominator for rates. Use raw latency_ms for combined percentiles since averaging p95 values is misleading. Synthetic identifiers use no real card numbers or credentials.

### Pricing

Amounts are integer paise. Rates use basis points. Each successful payment is charged the percentage rounded to the nearest paise plus the flat amount, then simulated tax at 18% of the fee. Failed and pending attempts have no charge. Each method uses the same initial tiers and can have independent rules.

| Amount in INR | Standard | Flat starter |
|---|---|---|
| Below 1,000 | 5% | 1 rupee flat |
| 1,000 to below 10,000 | 2% | 2% |
| 10,000 through 10 crore inclusive | 1% + 5 rupees | 1% + 5 rupees |

### Read-only examples

Connect your SQL client to payment_rca on the same PostgreSQL port as the chat database. Or run the examples from the backend folder with the default local user.

```powershell
Get-Content -Raw rca/investigate.sql | docker compose exec -T postgres psql -U copilot -d payment_rca -v ON_ERROR_STOP=1 -v day=2026-12-22
```

[Investigate a window](investigate.sql) compares TPAP failure rates, lists degraded health checks and follows individual transactions into logs and APM.

```sql
SET TIME ZONE 'Asia/Kolkata';
SELECT tpap_app, count(*) AS attempts,
       round(100.0 * count(*) FILTER (WHERE status='FAILED') / count(*), 2) AS failed_pct
FROM payment_details
WHERE created_at >= '2026-12-22 01:08' AND created_at < '2026-12-22 01:26'
  AND payment_method='upi'
GROUP BY tpap_app ORDER BY failed_pct DESC;

SELECT * FROM trace_details WHERE id = 98520408001;
```

## Evaluate the future agent

Use only the shuffled [questions](reports/2026-12-22.questions.json) and read-only access to the operational records as agent input. Keep this source directory, the [human answer key](reports/2026-12-22.md) and the [JSON answer key](reports/2026-12-22.json) evaluator-only. A dedicated read-only login and constrained tools should be configured when connecting an agent. No agent credentials were created here.

For each of 24 incidents, award one point each for identifying the affected segment, distinguishing failures from delays or pending requests, quantifying impact with the correct denominator, linking a matching trace and metric, and giving an evidence-supported cause. Separately track false alarms across the four healthy controls, tool calls, wall-clock duration and token usage. Distinguish the simulated cause from what a trace alone can prove. Healthy windows can include ordinary issuer declines.

[verify.sql](verify.sql) checks symptom counts and correlated evidence. [audit.sql](audit.sql) validates routes, methods and rates. To run independent checks of trace samples, controls and slab boundaries, use the following from backend.

```powershell
$env:TEST_RCA_DATE = "2026-12-22"
.\.venv\Scripts\python.exe -m pytest tests/test_rca_playground.py -q
Remove-Item Env:TEST_RCA_DATE
```
