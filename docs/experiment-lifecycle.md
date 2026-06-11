# Object Lifecycles — Context, Execution, Artifact

The platform manages **three types of objects**, each with its own lifecycle.
These are not sequential stages — they're concurrent state machines that
interact through lineage edges (Events).

Based on: `docs/re-architecture-spec.md` §5A (Vertex AI-informed data model).

---

## 1. The Three Object Types

```
Context  ───groups──→  Execution  ───produces/consumes──→  Artifact
```

| Object | What it is | State machine | Persisted in |
|--------|-----------|---------------|-------------|
| **Context** | A scope that groups related work | `OPEN → CONCLUDED` | `runs/{context_id}/context.json` |
| **Execution** | A tracked unit of compute | `PENDING → RUNNING → {COMPLETED,FAILED}` | `runs/{execution_id}/` directory |
| **Artifact** | A versioned data/model object | `RAW → CANDIDATE → BENCHMARKED → DEPLOYABLE → DEPLOYED` | R2 + local registry |

---

## 2. Context Lifecycle

A Context is a grouping scope. It doesn't run anything — it organizes.

### Context Types and Their Lifecycles

#### Project Context (e.g., `sn97`)
```
ACTIVE ──────────────────────────→ ARCHIVED
```
- Created once, lives forever (or until subnet work ends)
- Contains all Studies, Executions, Artifacts for this project
- State tracked in: `research-state.yaml`

#### Study Context (e.g., `h8_entropy_selection`)
```
DESIGNED → ACTIVE → CONCLUDED
              ↑         │
              └─────────┘  (iterate with new sub-study)
```
- **DESIGNED**: study.yaml written, hypothesis stated, budget set
- **ACTIVE**: trials are running or being analyzed
- **CONCLUDED**: hypothesis confirmed/rejected, findings recorded
- State tracked in: `experiments/{study}/study.yaml`
- Gate DESIGNED → ACTIVE:
  - [ ] Hypothesis has testable prediction
  - [ ] Budget defined
  - [ ] Success and failure criteria defined
  - [ ] All input artifacts identified
- Gate ACTIVE → CONCLUDED:
  - [ ] All planned trials completed (or budget exhausted)
  - [ ] Results compared against control
  - [ ] Hypothesis verdict recorded in findings.md
  - [ ] Hypothesis moved to archive (if concluded)

#### BenchmarkSuite Context (e.g., `king_watch_120_v2`)
```
BUILT → ACTIVE → DEPRECATED
```
- **BUILT**: prompts selected, teacher logits cached
- **ACTIVE**: used for evaluating models
- **DEPRECATED**: replaced by newer version (keep for historical comparison)
- Immutable once ACTIVE — changing prompts creates a new version

#### CandidateSet Context (e.g., `deploy_candidates_apr2026`)
```
OPEN → EVALUATED → DECIDED
```
- Groups models being considered for deployment
- DECIDED: one model selected for deployment, others archived

---

## 3. Execution Lifecycle

An Execution is a tracked unit of compute. Every GPU spend is an Execution.

### State Machine

```
CREATED → PREPARED → LAUNCHED → RUNNING → {COMPLETED | FAILED | INFRA_FAIL}
                                              │
                                     (if COMPLETED)
                                              │
                                         COLLECTED
```

### States

| State | Meaning | What happens |
|-------|---------|-------------|
| **CREATED** | Config written, run directory initialized | `runs/{id}/config.json` + `status.json` created |
| **PREPARED** | Input artifacts verified, preflight passed | All data/models accessible, credentials valid |
| **LAUNCHED** | Backend instance created, command dispatched | Instance handle recorded, status = "running" |
| **RUNNING** | Training/eval in progress on GPU | W&B metrics streaming, polling active |
| **COMPLETED** | Compute finished successfully | Exit code 0, results available |
| **FAILED** | Compute started but crashed | Failure classified (OOM, NaN, etc.) |
| **INFRA_FAIL** | Compute never started | Instance launch, SSH, or setup failed |
| **COLLECTED** | Results + artifacts gathered, instance destroyed | result.json, manifest.json, checkpoint in R2, instance destroyed |

### Gates

| Transition | Gate |
|-----------|------|
| CREATED → PREPARED | Input artifacts exist. Preflight zero FAILs. |
| PREPARED → LAUNCHED | Backend has available instances at budget. Training command builds. |
| LAUNCHED → RUNNING | Instance SSH verified. Process started. |
| RUNNING → COMPLETED | Exit code 0. Valid objective in result. |
| RUNNING → FAILED | Exit code ≠ 0. Failure classified. |
| COMPLETED → COLLECTED | **Checkpoint in R2** (model.safetensors verified). Postmortem captured. Instance destroyed. |
| FAILED → COLLECTED | Postmortem captured. Instance destroyed. (No checkpoint required.) |

### Execution Types

Each type produces different artifacts:

| Type | Inputs | Outputs | When to use |
|------|--------|---------|-------------|
| **TrainExecution** | dataset + model(s) + config | checkpoint(s) + metrics | Training a model |
| **EvalExecution** | model + eval benchmark | scores + per-prompt results | Evaluating a checkpoint |
| **DataPrepExecution** | raw data + config | processed dataset | Scoring, filtering, splitting data |
| **BenchmarkExecution** | model(s) + benchmark suite | comparison table | Comparing models |
| **RolloutExecution** | model + prompts | rollout dataset | Generating RL training data |
| **DeployGateExecution** | model + gate criteria | deploy decision | Go/no-go for submission |

---

## 4. Artifact Lifecycle

An Artifact is a versioned, typed data object. It has identity, lineage, and a promotion state.

### State Machine (Promotion)

```
RAW ──→ CANDIDATE ──→ BENCHMARKED ──→ DEPLOYABLE ──→ DEPLOYED
  │         │              │               │             │
  └─────────┴──────────────┴───────────────┴─────────────┘
                              │
                              ↓
                          ARCHIVED
```

### Promotion Rules

| Transition | Trigger | Who | Gate |
|-----------|---------|-----|------|
| **→ RAW** | Execution produces output | Automatic | Execution reached COLLECTED |
| **RAW → CANDIDATE** | Objective improves over study best | Automatic | Valid objective AND improvement |
| **CANDIDATE → BENCHMARKED** | Benchmark eval completes | Agent-triggered | Full benchmark on standard suite (120+ prompts) |
| **BENCHMARKED → DEPLOYABLE** | Deploy gate passes | Agent-triggered | Beats king on our eval (paired t-test p<0.05) |
| **DEPLOYABLE → DEPLOYED** | Submitted to subnet | **Human only** | Model on HF, test_miner passes, human approves |
| **any → ARCHIVED** | Superseded or expired | Semi-automatic | Better artifact at same or higher level |

### Artifact Types

| Type | Promotable? | Retention | Delete policy |
|------|------------|-----------|---------------|
| **DatasetArtifact** | No (separate lifecycle: validated → active → deprecated) | Permanent while active | Only if deprecated + no consumers |
| **CheckpointArtifact** | Yes (RAW → DEPLOYED) | 30 days unless promoted | Auto-archive after study concludes |
| **EvalResultArtifact** | No (read-only) | Permanent | Never delete |
| **RolloutArtifact** | No | 30 days | After study concludes |
| **TeacherCacheArtifact** | No | Until superseded | Human approval only |

### Lineage

Every Artifact records:
- **producer_execution_id**: which Execution created it
- **consumer_execution_ids**: which Executions consumed it (append-only)

This enables:
- Forward lineage: "what was built from this dataset?"
- Backward lineage: "what produced this checkpoint?"
- Impact analysis: "if I deprecate this dataset, what breaks?"

---

## 5. How the Three Lifecycles Interact

### Example: H8 Entropy Selection Study

```
[Context: Study "h8_entropy_selection"] ──── DESIGNED
     │
     │ contains
     │
     ├── [Execution: DataPrep "score_80k"]  ──── CREATED
     │       │
     │       ├── INPUT ← [Artifact: Dataset "continuations_80k@v2"]
     │       ├── INPUT ← [Artifact: Model "qwen35-4b-base@hf"]
     │       │
     │       └── OUTPUT → [Artifact: Dataset "continuations_80k_scored@v1"]  ──── RAW
     │
     ├── [Execution: Train "h8_hard30_cosine"]  ──── CREATED
     │       │
     │       ├── INPUT ← [Artifact: Dataset "continuations_hard_30pct@v1"]
     │       ├── INPUT ← [Artifact: Model "qwen35-35b-a3b@hf"]
     │       ├── INPUT ← [Artifact: Model "qwen35-4b-base@hf"]
     │       │
     │       └── OUTPUT → [Artifact: Checkpoint "h8_hard30/best@v1"]  ──── RAW
     │
     ├── [Execution: Eval "h8_hard30_eval"]  ──── CREATED
     │       │
     │       ├── INPUT ← [Artifact: Checkpoint "h8_hard30/best@v1"]
     │       ├── INPUT ← [Artifact: BenchmarkSuite "king_watch_120_v2"]
     │       │
     │       └── OUTPUT → [Artifact: EvalResult "h8_hard30_eval@v1"]  ──── RAW
     │
     └── [Execution: Benchmark "h8_comparison"]  ──── CREATED
             │
             ├── INPUT ← [Artifact: EvalResult "h8_hard30_eval@v1"]
             ├── INPUT ← [Artifact: EvalResult "h8_baseline_eval@v1"]
             ├── INPUT ← [Artifact: EvalResult "king_eval@v1"]
             │
             └── OUTPUT → [Artifact: BenchmarkResult "h8_comparison@v1"]  ──── RAW
```

### How Promotion Flows

```
Execution COMPLETED + COLLECTED
    → Artifact created as RAW
        → If objective improves: RAW → CANDIDATE
            → Agent triggers BenchmarkExecution
                → If benchmark passes: CANDIDATE → BENCHMARKED
                    → Agent triggers DeployGateExecution
                        → If gate passes: BENCHMARKED → DEPLOYABLE
                            → Human decides: DEPLOYABLE → DEPLOYED
```

---

## 6. Agent Skill Responsibilities Per Object

### Context operations
| Operation | Agent can? | Notes |
|-----------|-----------|-------|
| Create Study context | Yes (from study.yaml) | After DESIGN approval |
| Conclude Study | Yes (update state) | After all trials done |
| Create BenchmarkSuite | Yes (build + cache) | One-time setup |
| Create CandidateSet | Yes (group models) | Before deployment decision |

### Execution operations
| Operation | Agent can? | Notes |
|-----------|-----------|-------|
| CREATE (write config) | Yes | |
| PREPARE (preflight) | Yes | |
| LAUNCH (backend dispatch) | Yes | |
| MONITOR (poll) | Yes | |
| COLLECT (gather + destroy) | Yes | **Must verify R2 upload before destroy** |
| Classify failure | Yes | Using failure taxonomy |
| Retry on INFRA_FAIL | Yes (up to max_retries) | |

### Artifact operations
| Operation | Agent can? | Notes |
|-----------|-----------|-------|
| Create (as output of Execution) | Yes | Automatic on COLLECTED |
| Promote RAW → CANDIDATE | Yes | If objective improves |
| Promote CANDIDATE → BENCHMARKED | Yes (triggers eval) | Benchmark must complete |
| Promote BENCHMARKED → DEPLOYABLE | Yes (triggers gate) | Gate must pass |
| Promote DEPLOYABLE → DEPLOYED | **No — human only** | Irreversible on-chain |
| Archive | Yes (with policy) | After retention period |
| Delete | **No — human only** | Safety: never auto-delete |

---

## 7. The Research Outer Loop (Above Object Lifecycles)

The object lifecycles are the **platform layer**. Above them sits the **research loop**:

```
Observe (INTEL)
    → Orient (read findings, compare with king, identify gap)
        → Hypothesize (formulate testable prediction)
            → Design Study (study.yaml with pipeline, budget, criteria)
                → Execute Study (run the object lifecycles above)
                    → Analyze (compare results)
                        → Decide (archive / iterate / promote)
                            → Record (update findings.md, research-log.md)
                                → back to Observe
```

This is the OODA loop from `CLAUDE.md` autoresearch workflow. The object lifecycles
(Context, Execution, Artifact) are the machinery that makes the inner steps work.
The research loop is the intelligence that decides WHAT to run and WHY.

**The agent skill manages both**: it drives the research loop (what to do next)
AND orchestrates the object lifecycles (how to do it).
