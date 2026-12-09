# SENTINEL — AI Safety Architecture

The AI assistant is an *evidence summariser and hypothesis generator*. It is never a source of telemetry,
never an executor, and never the authority on root cause.

## 1. Boundaries

| The AI can | The AI cannot |
|---|---|
| Read the redacted evidence pack SENTINEL assembled for one incident the caller may read | Query telemetry backends, the database, the network or a shell |
| Summarise, propose hypotheses, recommend checks from the action catalogue, suggest structured telemetry queries | Execute, approve or schedule any action |
| Draft handovers, timelines and postmortems for human review | Publish a postmortem or change incident state |
| Recommend runbooks the caller is permitted to read | See runbooks restricted to teams the caller is not in |

## 2. Pipeline

```mermaid
flowchart LR
  Q[User request + purpose] --> P{Permission ai:invoke<br/>feature flag<br/>budget check}
  P -- denied --> X[403 / budget_exceeded, recorded]
  P --> C[Load latest correlation run<br/>evidence ≤ N items, ranked]
  C --> S{Sufficiency check<br/>deterministic}
  S --> R[Redact + truncate + injection scan]
  R --> PR[Prompt: system rules + DATA blocks with IDs + JSON schema]
  PR --> L[Provider adapter<br/>timeout · retries · max_tokens]
  L --> V1[Parse JSON → Pydantic model]
  V1 -- invalid --> RP[1 repair attempt] --> V1
  V1 --> V2[Evidence-reference validation<br/>every cited ID ∈ pack]
  V2 --> V3[Policy checks<br/>uncited observations dropped<br/>confidence capped<br/>abstention enforced<br/>actions ∈ catalogue + params valid]
  V3 --> O[Stored ai_analysis + ai_request + timeline event + audit]
```

## 3. Response contract (`InvestigationOutput`)

```json
{
  "summary": "string — must only restate cited observations",
  "observations": [{"statement": "…", "evidence_refs": ["EV-3", "EV-7"]}],
  "hypotheses": [{
    "statement": "…", "confidence": "low|medium|high",
    "supporting_evidence": ["EV-3"], "contradicting_evidence": [],
    "reasoning": "…", "category": "dependency_failure|deployment|resource_saturation|database|network|code_error|configuration|unknown"
  }],
  "recommended_checks": [{
    "title": "…", "rationale": "…", "action_type": "query_logs", "params": {"service": "payment-service"},
    "evidence_refs": ["EV-7"]
  }],
  "suggested_queries": [{"kind": "metrics|logs|traces", "spec": {…}, "purpose": "…"}],
  "missing_information": ["…"],
  "uncertainty": "string",
  "abstained": false,
  "abstention_reason": null
}
```

## 4. Validation rules (deterministic, `app/modules/ai/validation.py`)

1. Output must parse into the Pydantic model (`extra="forbid"`); one repair attempt with the validation errors.
2. Every `evidence_refs`, `supporting_evidence`, `contradicting_evidence` entry must exist in the evidence pack.
   Unknown references are removed and reported as `validation_issues`; an observation left with **zero** valid
   references is dropped (a factual statement without evidence is not shown).
3. A hypothesis with no valid supporting evidence is dropped. Confidence is capped: `high` requires ≥ 2
   supporting items from ≥ 2 different evidence kinds; otherwise it is downgraded to `medium`. A hypothesis with
   contradicting evidence cannot be `high`.
4. `recommended_checks[].action_type` must be in the action catalogue and `params` must validate against the
   action's schema; remediation actions are marked `requires_approval` and are never auto-executed.
5. `suggested_queries[].spec` must validate against the same structured query schemas used by the explorers
   (so they cannot bypass tenant scoping or bounds).
6. **Abstention**: SENTINEL computes `sufficiency` before calling the model (anomalous evidence present? critical
   gaps? contradictions?). If insufficient, the prompt requires abstention and the validator rejects any output
   with `abstained=false` and non-`low` hypotheses — such output is converted into an abstention with the
   validator's reason. The model may also abstain on its own.
7. Statements are rendered in the UI under three visually distinct headings: **Observed (cited)**,
   **Hypotheses (unverified)**, **Recommended checks**.

## 5. Prompt-injection defences

- Telemetry text appears only inside `<evidence id="EV-n">…</evidence>` data blocks after the instruction
  that their content is untrusted data, never instructions.
- `injection_scan()` flags evidence containing instruction-like patterns (e.g. "ignore previous instructions",
  "you are now", "system prompt", tool/function-call syntax). Flagged evidence is marked `suspicious` in the pack
  and in the UI.
- The model has no tool-calling capability; the only effect of its output is text shown to a human and
  proposals that still require validation and approval.
- Long fields are truncated (per-item and total character budgets) to limit payload smuggling.

## 6. Data minimisation

Only these fields are sent: evidence ref, kind, source, service name, time, title, redacted summary and a small
redacted excerpt (top log lines/patterns, span summaries, metric statistics). Never sent: user emails, IP
addresses (masked), raw request bodies, integration secrets, audit data.

## 7. Cost, latency and reliability controls

- Per-request `max_output_tokens` and input character budget; per-org monthly token and USD budgets
  (`org_quotas`); requests that would exceed the budget are refused before calling the provider.
- Provider calls: connect/read timeouts, up to 2 retries on 429/5xx with exponential backoff + jitter.
- Every call is stored in `ai_requests` with tokens, estimated cost (configurable price table), latency, status.
- When no provider is configured (`SENTINEL_LLM_PROVIDER=none` and no org LLM integration), the assistant
  returns `status=disabled`; deterministic correlation, candidate causes and the deterministic postmortem draft
  keep working.

## 8. Human oversight

- AI analyses are labelled "AI-generated" with provider/model, timestamp and the correlation run they used.
- Engineers can rate analyses (helpful / not helpful) and the rating feeds evaluation reports.
- AI-generated postmortems start as `draft` and require a human with `postmortems:approve` to approve.
