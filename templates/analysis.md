# Analysis: {study_name}

**Date**: {date}
**Hypothesis**: {hypothesis_id} — {hypothesis_statement}
**Prediction**: {prediction}

## Comparison Table

| Model | KL (our eval) | Source | vs Baseline | vs King | Cost | Steps | Notes |
|-------|-------------|--------|------------|---------|------|-------|-------|
| Baseline (untrained) | | — | — | | — | — | |
| King ({model}) | | benchmark | | — | — | — | |
| Control ({control_run}) | | {benchmark\|holdout} | | | | | |
| Variant 1 ({name}) | | {benchmark\|holdout} | | | | | |
| Variant 2 ({name}) | | {benchmark\|holdout} | | | | | |

## Verdict

**{CONFIRMED | REJECTED | INCONCLUSIVE}**

{One paragraph explaining why, with key numbers.}

## Key Finding

{One sentence — the most important thing learned.}

## Statistical Significance

{If multiple seeds: paired t-test results. Otherwise: "Single-seed eval — directional only."}

## Recommended Next Action

{What should happen next based on these results? Archive hypothesis? Iterate with refinement? Promote best model?}

## Cost Summary

| Item | Cost |
|------|------|
| Data prep (compare: none steps) | $ |
| Training runs | $ |
| Eval runs | $ |
| Total | $ |
