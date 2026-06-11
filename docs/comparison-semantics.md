# Comparison Semantics

Reference for how `/rig-analyze` determines which executions are comparable and which metrics are authoritative. Skill files reference this doc — do not duplicate.

## `compare` Field

Declared per pipeline step in `study.yaml`. Tells analyze whether this step's output enters the comparison table.

```yaml
compare: none | provisional | authoritative
```

| Value | Meaning | Analyze behavior |
|-------|---------|-----------------|
| `none` | No comparison metric. DATA_PREP, infra, rollout steps. | Skip in comparison table. Include in cost summary only. |
| `provisional` | Produces a metric (e.g., holdout KL) that enters the table unless superseded. | Include, but replaced by authoritative metric for same model when available. |
| `authoritative` | Produces the ground-truth comparison metric (standardized benchmark). | Always used. Supersedes provisional for same model. |

**Defaults** (when `compare` is omitted, infer from `type`):

| `type` | Default `compare` |
|--------|-------------------|
| `DATA_PREP` | `none` |
| `TRAIN` | `provisional` |
| `EVAL` | `authoritative` |
| `BENCHMARK` | `authoritative` |
| `ROLLOUT` | `none` |
| `DEPLOY_CHECK` | `none` |

Explicit declaration always overrides the default.

## `evaluates` Field

Declared on `compare: authoritative` steps that evaluate **multiple models** in one execution. Maps metric keys in `result.json.metrics` to the artifact IDs being evaluated.

```yaml
evaluates:                       # required for multi-model authoritative steps
  metric_key: artifact_id        # result.json.metrics[key] → authoritative value for this artifact
```

**Rules**:
- Values must be stable artifact identities (same IDs declared in `inputs`/`outputs` elsewhere in the pipeline). Never temporary paths or ad-hoc names.
- `evaluates` is **required** when an authoritative step evaluates multiple models.
- `evaluates` is **optional** for single-model authoritative steps — inferred from the single input artifact + `result.json.objective`.
- `evaluates` is **not used** on `provisional` or `none` steps.

## Metric Precedence

```
authoritative > provisional > (not declared)
```

| Metric source | Precedence | Used for |
|--------------|------------|----------|
| Benchmark / standardized eval | `authoritative` | Final comparison, promotion evidence |
| Holdout / validation | `provisional` | Comparison fallback when no benchmark exists |
| Training objective (loss) | Not in table | Diagnostic context only (in Notes column or cost summary) |

## result.json Contract

`result.json` follows `rig/trial/schema.py:TrialResult`. Key fields for comparison:
- `objective` (float|null): primary metric. Non-null for TRAIN (holdout KL), null for DATA_PREP.
- `metrics` (dict): key → value map. For multi-model EVAL steps, keys MUST match `evaluates` keys in study.yaml.

See `/rig-trial` SKILL.md §result.json Metrics Contract for per-execution-type details.

## Analyze Filtering and Precedence Algorithm

1. **Read declarations**: For each pipeline step in `study.yaml`, note `compare` (apply default from `type` if omitted) and `evaluates` (if present).
2. **Filter**: Only include steps where `compare != none` AND tracker status is `completed`.
3. **Join**: For each eligible step, load `runs/{trial_id}/result.json` via tracker's trial_id.
4. **Apply precedence**:
   - For each `authoritative` step with `evaluates`: extract `metrics[key]` per entry → map to artifact ID.
   - For each `provisional` step: identify its output artifact from `study.yaml.outputs`.
   - If an authoritative metric exists for the same artifact → use authoritative, note provisional in "Notes".
   - If no authoritative coverage → use provisional, annotate as "(holdout)" in Source column.
5. **Build table**: Include Source column ("benchmark" or "holdout").
6. **Apply criteria**: Use `study.yaml.success_criteria` against the comparison table values.

## Pipeline Boundary Rule

Pipeline steps are **execution steps only**. Each step runs on a backend (or locally), consumes input artifacts, and produces output artifacts. Comparison, decision-making, and reflection are outer-loop lifecycle stages (`/rig-analyze`, `/rig-reflect`) — they read pipeline outputs but are NOT pipeline steps.

**Test**: If a step has no backend, no inputs, no outputs, and no estimated_cost, it is not an execution step and does not belong in the pipeline.

## Example: H8 Entropy Selection

```yaml
pipeline:
  - step: score_samples
    type: DATA_PREP
    compare: none

  - step: select_hard_samples
    type: DATA_PREP
    compare: none

  - step: train_hard_30pct
    type: TRAIN
    compare: provisional        # holdout KL from training

  - step: train_hard_50pct
    type: TRAIN
    compare: provisional

  - step: train_baseline_80k
    type: TRAIN
    compare: provisional

  - step: eval_all
    type: EVAL
    compare: authoritative
    evaluates:
      eval_h8_hard30: sn97/checkpoint/h8_hard30_cosine@best
      eval_h8_hard50: sn97/checkpoint/h8_hard50_cosine@best
      eval_baseline_80k: sn97/checkpoint/h8_baseline_80k@best
```

Analyze reads this and knows:
- Skip score_samples and select_hard_samples (none)
- Include train_* as provisional comparison sources
- eval_all is authoritative — its `evaluates` maps each metric to a specific checkpoint
- The benchmark metric for `sn97/checkpoint/h8_hard30_cosine@best` supersedes train_hard_30pct's holdout KL
