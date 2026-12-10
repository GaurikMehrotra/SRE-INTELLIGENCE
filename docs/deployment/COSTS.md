# Cost assumptions

These are planning estimates, not quotes. They use **AWS us-east-1 on-demand list prices as understood when this
document was written**. Prices change and vary by region, so check them with the
[AWS Pricing Calculator](https://calculator.aws/) before you commit. Taxes, support plans and Free Tier credits
are ignored.

## 1. Infrastructure (Terraform demo environment, running 24×7)

| Item | Assumption | ≈ USD / month |
|---|---|---|
| EC2 `t3.large` (2 vCPU, 8 GiB) | $0.0832/h × 730 h | 60.70 |
| EBS gp3 root volume, 60 GiB | $0.08/GiB-month (baseline 3,000 IOPS and 125 MB/s are included) | 4.80 |
| Public IPv4 (Elastic IP attached) | $0.005/h × 730 h | 3.65 |
| EBS snapshots (DLM, 7 daily) | Incremental; assume ~20 GiB stored at $0.05/GiB-month | 1.00 |
| Data transfer out | Demo traffic stays well inside the 100 GB/month free allowance | 0.00 |
| SSM Parameter Store (standard), Session Manager | Free tier | 0.00 |
| CloudWatch auto-recover alarm | 1 standard alarm | 0.10 |
| Route 53 hosted zone (optional) | $0.50 per zone plus queries | 0.50 |
| AWS Budgets | The first budgets are free | 0.00 |
| **Total** | | **≈ 70–71** |

Levers:

- **Stop the instance** outside demo hours. Compute stops billing; EBS and the IPv4 address keep billing,
  ≈ $8.50/month. 40 h/week of uptime brings the total to ≈ $23/month.
- **`t3.xlarge`** (16 GiB) gives faster builds and headroom: +$60.70/month.
- **Savings Plan / Reserved Instance** (1 year, no upfront) is typically 30–40% off compute.
- **Drop the demo stack** (see [DEPLOYMENT.md §5](DEPLOYMENT.md#5-without-the-demo-environment)). That frees about
  2 GiB of RAM; a `t3.medium` (4 GiB, $30.40/month) is then a tight but workable option for a small team.
- **Telemetry retention** (`PROMETHEUS_RETENTION`, Loki/Tempo configs) drives disk growth. At the demo load
  generator's ~8 req/s, expect roughly 1–2 GiB per week across Prometheus, Loki and Tempo.

The Terraform `aws_budgets_budget` alerts at 80% (actual) and 100% (forecast) of `monthly_budget_usd`, which
defaults to 100.

## 2. AI provider usage

AI is optional and billed by the provider per token. SENTINEL estimates the cost of every request from
`SENTINEL_LLM_PRICE_PER_1K_INPUT_USD` and `SENTINEL_LLM_PRICE_PER_1K_OUTPUT_USD`. The defaults, $0.003 and
$0.015 per 1k tokens, are placeholders; **set your model's actual prices**.

Upper bound per analysis with the default limits:

| Component | Limit | Tokens (≈ chars ÷ 4) | Cost at default prices |
|---|---|---|---|
| Input (system prompt plus evidence pack) | `SENTINEL_LLM_MAX_INPUT_CHARS` = 60,000 chars | ≈ 15,000 | ≈ $0.045 |
| Output | `SENTINEL_LLM_MAX_OUTPUT_TOKENS` = 2,000 | 2,000 | ≈ $0.030 |
| Schema-repair retry (at most once, only on invalid output) | same again | — | up to ×2 |
| **Worst case per analysis** | | | **≈ $0.075–0.15** |

Typical evidence packs are much smaller than the cap. Example planning figure: 10 incidents/day × 3 analyses
each (e.g. summary, hypotheses, handover) × ~$0.05 ≈ **$45/month**.

Hard limits that cap spend:

- per-organisation monthly **token** and **USD** budgets (Settings → Quotas), checked *before* each provider call;
- `SENTINEL_RATE_LIMIT_AI_PER_USER` (default 20 requests/min);
- `SENTINEL_LLM_PROVIDER=none` disables AI entirely, at zero cost. Deterministic features keep working.

A self-hosted model via `openai_compatible` costs only the host it runs on. A GPU instance is outside this
estimate.

## 3. E-mail

Mailpit (bundled) captures mail and costs nothing. A real SMTP relay, such as Amazon SES at about $0.10 per 1,000
e-mails, is negligible at the volumes SENTINEL sends: verification, password reset, invitations and
notifications.
