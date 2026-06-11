# ML Research Lifecycle & Skill System Design

**Date**: 2026-04-10
**Status**: Methodology design — no implementation
**Input**: re-architecture-spec.md, BMAD-METHOD, Vertex AI, Google ML Rules, MLflow Model Registry, current autoresearch workflow

---

## 1. Executive Summary

The question is not "what stages should an experiment go through?" — that's the wrong framing. The question is: **what is the natural shape of ML research, and how should tools conform to it?**

ML research is a **nested OODA cycle** (Observe-Orient-Decide-Act) where the inner loop runs experiments and the outer loop reflects on accumulated evidence to steer direction. This is fundamentally different from software product development (BMAD's domain), which is a **progressive refinement** from requirements to implementation.

The recommended design is a **two-loop, file-driven system** where:
- The **outer loop** (research cycle) is driven by a conductor skill (`/rig`) that reads state files, determines phase, and recommends actions
- The **inner loop** (execution cycle) is driven by reusable operation skills (`/rig-trial`, `/rig-eval`, `/rig-promote`, etc.) that can be invoked by the conductor, by humans, or by automation
- **File artifacts** serve as the handoff mechanism between loops and between sessions: `situation.yaml` (orientation), `study.yaml` (design), `tracker.yaml` (execution progress), `analysis.md` (results), `decision.yaml` (outer-loop verdict)
- The conductor owns "what and why"; operations own "how". Operations are independently invocable — not locked inside the conductor

---

## 2. What BMAD Gets Right and What Does Not Transfer

### Transfers to ML research

| BMAD Concept | Why It Works for Us |
|-------------|-------------------|
| **File artifacts as checkpoints** | `research-state.yaml`, `study.yaml`, `result.json` — already doing this. BMAD validates the pattern. |
| **"Read the repo = know the state"** | Critical for multi-session research. An agent starting a new session must reconstruct context from files alone. |
| **Templates for stage artifacts** | Study definitions, eval reports, hypothesis records should have standard templates. Prevents ad-hoc formatting. |
| **Human-in-the-loop gates** | Deployment is irreversible. Hypothesis approval matters. Not everything should be auto-piloted. |
| **Version-controlled decision history** | Git commits as decision log. `research-log.md` as narrative timeline. Both valuable. |
| **Conductor / help entry point** | A single "where am I, what next?" command is essential. The current autoresearch decision tree in CLAUDE.md is this, implicitly. |

### Does NOT transfer

| BMAD Concept | Why It Doesn't Fit |
|-------------|-------------------|
| **Linear stage ordering** | ML research is cyclic. You go backwards (eval shows hypothesis wrong → redesign). BMAD's BA→SA→UX→PM→Dev flow is one-directional. |
| **Persona-based agents** | BMAD's "Analyst writes PRD, Architect writes design" persona split doesn't map. In ML research, the same agent does experiment design, execution, and analysis. The work is contextual, not role-based. |
| **Fixed deliverable types** | BMAD's PRD/Architecture/Story deliverables are universal across software projects. ML deliverables are method-specific (distillation study ≠ SFT study ≠ RL study). |
| **One-way artifact dependency** | BMAD: PRD → Architecture → Design → Plan → Code. Each artifact builds on the previous, never loops back. ML: eval results feed back to experiment design. The dependency graph has cycles. |
| **Product-oriented framing** | BMAD asks "what should we build?" ML research asks "what is true?" Different epistemology, different workflow shape. |

### The key insight from BMAD we SHOULD adopt

**BMAD's most valuable idea is not its stages — it's the principle that workflow state should be fully reconstructable from repo files.** An agent dropping into a project cold should be able to read a small set of files and know: (1) what's been done, (2) what's happening now, (3) what should happen next. Our autoresearch workflow in CLAUDE.md already does this with `research-state.yaml` → `findings.md` → `research-log.md`. BMAD validates this pattern and suggests we should formalize it further with templates and checklists.

---

## 3. Candidate Lifecycle Models Compared

### Model A: Single linear pipeline

```
INTEL → DESIGN → PREPARE → EXECUTE → EVALUATE → COMPARE → DECIDE
```

**Pros**: Simple, easy to explain, clear ordering.
**Cons**: Doesn't model iteration. After DECIDE, you go back to DESIGN — but the model doesn't represent this. Doesn't model parallel trials. Doesn't distinguish objects with different lifecycles.
**Verdict**: Too simple. This is what my previous `experiment-lifecycle.md` attempted and it was correctly rejected.

### Model B: Multi-object parallel lifecycles

```
Context:   DESIGNED → ACTIVE → CONCLUDED
Execution: CREATED → PREPARED → LAUNCHED → RUNNING → COMPLETED → COLLECTED
Artifact:  RAW → CANDIDATE → BENCHMARKED → DEPLOYABLE → DEPLOYED
```

**Pros**: Models each object type accurately. Supports parallel executions. Artifact promotion is clean.
**Cons**: Missing the research reasoning layer. These are platform mechanics, not research methodology. An agent looking at these state machines knows HOW to run a trial but not WHAT to run or WHY. No feedback loop representation.
**Verdict**: Good platform layer, but incomplete as a research workflow. This is what the current `experiment-lifecycle.md` describes — correct for the platform, wrong as the complete picture.

### Model C: Two-loop nested cycle

```
OUTER LOOP (research cycle — weeks):
  OBSERVE → ORIENT → HYPOTHESIZE → DESIGN STUDY → [INNER LOOP] → ANALYZE → REFLECT
                                                                      │
                                                                      ↓
                                                              back to OBSERVE
                                                              
INNER LOOP (execution cycle — hours/days):
  Object lifecycles: Context, Execution, Artifact state machines
  (run study, collect results, promote artifacts)
```

**Pros**: Correctly models the cyclic nature of research. Separates "what to do" (outer loop) from "how to do it" (inner loop). The inner loop is the platform machinery. The outer loop is the research intelligence.
**Cons**: More complex. The two loops need a clear interface.
**Verdict**: This is the right model. But needs refinement on the interface between loops.

### Model D: Three-layer hierarchy

```
STRATEGY LAYER (outer loop):   research direction, hypothesis portfolio, resource allocation
CAMPAIGN LAYER (study):        study definition, trial orchestration, result comparison
EXECUTION LAYER (trial):      single trial lifecycle, backend dispatch, artifact management
```

**Pros**: Adds a strategic layer above the tactical cycle. Maps to real research: you have multiple hypotheses, you decide which to investigate, you allocate resources.
**Cons**: Adds complexity without clear benefit at our current scale (1-3 active hypotheses). The strategy layer is what the human does; the agent assists.
**Verdict**: Correct for large teams. Over-engineered for us. The outer loop (Model C) subsumes the strategy layer.

### Recommendation: Model C (Two-Loop) with BMAD-style file artifacts

The two-loop model is the right structure because:
1. It correctly represents ML research as cyclic, not linear
2. It separates reasoning (outer loop) from execution (inner loop)
3. The inner loop maps cleanly to our rig platform (Context/Execution/Artifact)
4. The outer loop maps to the autoresearch protocol already in CLAUDE.md
5. BMAD's file-driven handoff principle applies at the loop boundary — the outer loop produces files (study.yaml) that the inner loop consumes

---

## 4. Recommended Lifecycle Model

### Two Loops, One Conductor

```
┌─────────────────────────────────────────────────────┐
│                  OUTER LOOP                          │
│             (Research Reasoning)                     │
│                                                     │
│  OBSERVE ──→ ORIENT ──→ HYPOTHESIZE ──→ DESIGN     │
│     ↑                                     │         │
│     │                                     ↓         │
│  REFLECT ←── ANALYZE ←────────── [INNER LOOP]      │
│                                                     │
└─────────────────────────────────────────────────────┘
                        │
                        ↓
┌─────────────────────────────────────────────────────┐
│                  INNER LOOP                          │
│           (Execution Machinery)                      │
│                                                     │
│   Context lifecycle:   DESIGNED → ACTIVE → CONCLUDED│
│   Execution lifecycle: CREATED → ... → COLLECTED    │
│   Artifact lifecycle:  RAW → ... → DEPLOYED         │
│                                                     │
└─────────────────────────────────────────────────────┘
```

### Outer Loop: Research Reasoning Cycle

| Phase | What happens | Key file artifact | Agent role |
|-------|-------------|-------------------|-----------|
| **OBSERVE** | Check competition state. King? Discord? Rule changes? | `news/discord-intel/{date}.md`, updated `research-state.yaml` target | Fully automated |
| **ORIENT** | Read accumulated knowledge. Where are we? What's the gap? What's been tried? | Read `findings.md`, `research-state.yaml`, W&B comparison | Automated (synthesis) |
| **HYPOTHESIZE** | Formulate a testable prediction based on orientation | Updated `research-state.yaml` hypotheses | Agent proposes, human approves |
| **DESIGN** | Write formal study definition with pipeline, budget, criteria | `experiments/{slug}/study.yaml` | Agent drafts, human approves |
| **[INNER LOOP]** | Execute the study using platform machinery | `runs/` directories, W&B, R2 artifacts | Automated (platform) |
| **ANALYZE** | Compare results across study trials. Did hypothesis hold? | `experiments/{slug}/analysis.md` | Automated (comparison) |
| **REFLECT** | Update accumulated knowledge. What did we learn? What next? | Updated `findings.md`, `research-log.md` entry | Agent proposes, human reviews |

**Key property**: The outer loop is a cycle. After REFLECT, you go back to OBSERVE. Each iteration either:
- Confirms the hypothesis → promote model → maybe deploy
- Refines the hypothesis → design follow-up study
- Rejects the hypothesis → archive, pick next hypothesis
- Reveals new information → pivot to new direction

### Inner Loop: Execution Machinery

The inner loop is the object lifecycle system from the spec (Section 5A). It runs studies by:
1. Creating Contexts (studies)
2. Creating and running Executions (trials)
3. Producing and promoting Artifacts (checkpoints, eval results)

The inner loop is method-agnostic — it works the same for distillation, SFT, and RL. The method adapter (Section 15.4 of spec) translates between generic platform contracts and method-specific scripts.

### Interface Between Loops

The boundary between outer and inner loops is **file-driven** (BMAD principle):

| Direction | File | Content |
|-----------|------|---------|
| Outer → Inner | `experiments/situation.yaml` | Current research position, gap, reasoning for hypothesis choice |
| Outer → Inner | `experiments/{slug}/study.yaml` | Study definition: pipeline, params, budget, criteria |
| Inner ↔ Inner | `experiments/{slug}/tracker.yaml` | Study execution manifest: planned/done/failed/pending trials. Updated continuously. |
| Inner → Outer | `runs/{trial_id}/result.json` | Per-trial canonical result |
| Inner → Outer | `experiments/{slug}/analysis.md` | Results: comparison table, hypothesis verdict |
| Outer → Outer | `experiments/{slug}/decision.yaml` | Outer-loop decision: archive/iterate/promote + next actions |
| Inner → Outer | `registry.json` | Artifact promotion state |

---

## 5. Recommended Skill System

### Conductor + reusable operations (not monolith, not fragmented suite)

**Recommendation: One conductor skill for the outer loop + a set of reusable operation skills for the inner loop.**

The conductor and operations are separated because they serve different purposes and have different consumers:

- **Conductor** (`/rig`): Drives the outer research loop. Reads state files, determines phase, recommends next action. Always invoked by a human or session-start. Needs full research context.
- **Operations** (`/rig-trial`, `/rig-eval`, `/rig-promote`, etc.): Execute specific inner-loop actions. Can be invoked by the conductor, by a human directly, by automation (batch HPO), or by another agent. Need only their own input contracts, not full research context.

This separation matters because:
1. **Batch HPO** needs to call `trial launch` + `trial collect` in a loop without re-reading all of findings.md each time
2. **Parallel execution** needs multiple `trial` operations running concurrently — a monolith conductor can't do this
3. **Cross-repo reuse**: inner-loop operations work identically in sn97 and sn120. The conductor's decision tree is project-specific.
4. **Testability**: operations can be tested independently with mock inputs

### Conductor skill

The conductor (`/rig`) owns the outer loop:

1. **On entry**: Read `research-state.yaml`, `experiments/situation.yaml`, `findings.md`
2. **Determine phase**: Which outer-loop stage are we in? (OBSERVE → ORIENT → HYPOTHESIZE → DESIGN → running study → ANALYZE → REFLECT)
3. **Recommend next action**: Based on decision tree
4. **Delegate to operations**: Invoke the right operation skill for execution
5. **Update state**: Write file artifacts after each transition

```
/rig                         # Conductor: read state, determine phase, recommend next action
```

The conductor's decision tree is project-specific and lives in the task repo's CLAUDE.md (or a dedicated conductor config). The conductor SKILL.md in the rig package provides the framework; the task repo provides the policy.

### Operation skills (reusable, independently invocable)

```
# Outer-loop operations (produce research artifacts)
/rig-observe                 # Check king + Discord + rules → update research-state.yaml
/rig-orient                  # Synthesize position → write situation.yaml
/rig-design <hypothesis>     # Write study.yaml from hypothesis
/rig-analyze <study>         # Compare study results → write analysis.md
/rig-reflect                 # Update findings.md, archive hypothesis, write decision.yaml

# Inner-loop operations (execute platform machinery)
/rig-trial launch <study>    # Launch a trial from study.yaml
/rig-trial status <id>       # Check trial lifecycle state
/rig-trial collect <id>      # Collect results + postmortem + R2 upload + destroy
/rig-eval <model>            # Run benchmark eval (Modal quick_eval)
/rig-promote <artifact>      # Move artifact through promotion states
/rig-compare <study>         # W&B cross-trial comparison
/rig-study status <study>    # Study-level status (which trials done/pending/failed)
```

### Why this split, not the alternatives

**vs. Pure monolith** (everything in one SKILL.md):
- Monolith forces serial execution — can't run 3 trials in parallel
- Monolith couples outer-loop reasoning with inner-loop operations — hard to reuse operations across projects
- Monolith becomes a 500-line prompt that's hard to maintain

**vs. Fully fragmented suite** (each operation is standalone):
- Fragmented suite has no "where am I?" entry point — user must know the workflow
- Fragmented suite risks out-of-order execution (running analyze before trials complete)
- Fragmented suite duplicates state-reading logic across every skill

**The recommended split**: Conductor owns the "what" and "why". Operations own the "how". The conductor calls operations; operations don't need to know about the conductor. Operations can also be called directly when the human or automation knows what to do.

---

## 6. Stage-by-Stage: Inputs / Outputs / Gates

### OBSERVE

| | Detail |
|-|--------|
| **Trigger** | Session start, or >24h since last observe |
| **Inputs** | arbos API, Discord channel, `research-state.yaml` (last_discord_intel) |
| **Actions** | Check king via API. Export Discord if stale. Check for rule changes. |
| **Outputs** | Updated `research-state.yaml` target section. `news/discord-intel/{date}.md` if new intel. |
| **Gate → ORIENT** | King status current. Intel ≤24h old. No unprocessed rule changes. |
| **File consumed by next stage** | `research-state.yaml` |

### ORIENT

| | Detail |
|-|--------|
| **Trigger** | After OBSERVE, or when user asks "where are we" |
| **Inputs** | `research-state.yaml`, `findings.md`, `research-log.md` (last ~5 entries), W&B comparison, R2 artifact inventory |
| **Actions** | Synthesize current position: best model, gap to king, hypotheses tried, what worked/failed, remaining budget, blockers. |
| **Outputs** | `experiments/situation.yaml` — machine-readable snapshot of current research position. Also updates `research-state.yaml` if corrections found. |
| **Gate → HYPOTHESIZE** | `situation.yaml` written. Agent and human agree on position. No unresolved blockers. |
| **File consumed by next stage** | `experiments/situation.yaml` (why current hypothesis was selected, what the gap is, what constraints apply) |

**Why ORIENT must produce a file artifact** (not just verbal summary):

The "read the repo = know the state" principle requires that every phase transition be reconstructable from files. Without a persisted orientation artifact:
- A new session can't reconstruct WHY the current hypothesis was chosen
- The gap analysis, budget status, and blocker assessment live only in chat context
- The HYPOTHESIZE stage has no machine-readable input to validate against

`situation.yaml` captures:
```yaml
_schema: Situation
_schema_version: "1"
as_of: "2026-04-10T12:00:00Z"
king:
  uid: 192
  model: "22oseni/sn-00728"
  kl_arbos: 0.0763
  kl_ours: 0.1146
our_best:
  model: "h7_fresh_80k_cosine"
  kl_ours: 0.1111
  status: "checkpoint_lost"
gap_analysis: "H7 beats king by 3% on our eval but checkpoint lost. LR exhausted."
hypotheses_tried: ["H1..H7 concluded — LR/schedule/data-quantity explored"]
hypotheses_available: ["H8 entropy selection", "H9 TAD+mixed loss", "H2 MoE-aware", "H3 TTM"]
blockers: ["H7 checkpoint lost — must retrain to recover"]
budget_remaining_usd: 200.0
recommended_next: "H8 — entropy-based sample selection (highest expected impact)"
reasoning: "LR is exhausted. Data quality > data quantity. H8 tests this directly."
```

### HYPOTHESIZE

| | Detail |
|-|--------|
| **Trigger** | Current hypothesis concluded/archived, OR new intel suggests pivot |
| **Inputs** | `findings.md` (lessons), `literature/` (techniques), `docs/hypothesis-archive.yaml` (what's been tried) |
| **Actions** | Formulate testable prediction. Check literature for evidence. Estimate feasibility. |
| **Outputs** | New hypothesis entry in `research-state.yaml`. |
| **Gate → DESIGN** | Hypothesis has: (1) testable prediction, (2) estimated impact, (3) known method. **Human approves.** |
| **File consumed by next stage** | `research-state.yaml` hypothesis entry |

### DESIGN

| | Detail |
|-|--------|
| **Trigger** | Approved hypothesis ready for execution |
| **Inputs** | Hypothesis from `research-state.yaml`, method adapter for search space, backend availability, budget constraints |
| **Actions** | Write `study.yaml`: pipeline steps, input/output artifacts, params, budget, success/failure criteria. Include control run. |
| **Outputs** | `experiments/{slug}/study.yaml` |
| **Gate → [INNER LOOP]** | Study has: (1) defined pipeline with all steps, (2) budget cap, (3) success AND failure criteria, (4) control/baseline run, (5) all input artifacts identified. **Human approves.** |
| **File consumed by next stage** | `experiments/{slug}/study.yaml` |

### [INNER LOOP] — Execute Study

The inner loop runs the object lifecycles from the platform spec. It processes `study.yaml` step by step:

For each step in the study pipeline:
1. **Verify inputs** — artifacts exist, preflight passes
2. **Create Execution** — write config, init run directory
3. **Launch** — dispatch to backend
4. **Monitor** — poll, watchdog, early stop
5. **Collect** — gather results, postmortem, upload to R2
6. **Record** — write result.json, manifest.json, update status

The inner loop also handles:
- Artifact promotion (RAW → CANDIDATE if objective improves)
- Failure classification and retry
- Cost tracking and budget enforcement

**The inner loop produces**: `runs/{trial_id}/result.json` for each trial, checkpoints in R2, W&B runs.

### ANALYZE

| | Detail |
|-|--------|
| **Trigger** | All study trials completed (or budget exhausted) |
| **Inputs** | `runs/{trial_id}/result.json` for all trials in study, `experiments/{slug}/study.yaml` (criteria) |
| **Actions** | Build comparison table. Apply success/failure criteria. Statistical significance if multiple seeds. Compare vs baseline and king. |
| **Outputs** | `experiments/{slug}/analysis.md` — comparison table, hypothesis verdict, key numbers. |
| **Gate → REFLECT** | All planned trials evaluated. Comparison complete. Verdict clear. |
| **File consumed by next stage** | `experiments/{slug}/analysis.md` |

### REFLECT

| | Detail |
|-|--------|
| **Trigger** | Analysis complete for current study |
| **Inputs** | `experiments/{slug}/analysis.md`, `findings.md`, `research-state.yaml` |
| **Actions** | Update findings with new knowledge. Write decision record (archive/iterate/promote + next actions). Update hypothesis status. Append to research-log. Commit. |
| **Outputs** | `experiments/{slug}/decision.yaml` — machine-readable decision (verdict, actions, next study). Updated `findings.md`, `research-state.yaml`, `research-log.md` entry. Hypothesis archived or iterated. |
| **Gate → OBSERVE** | `decision.yaml` written. Findings updated. Hypothesis status resolved. Git committed. |
| **File consumed by next stage** | `experiments/{slug}/decision.yaml` (machine-readable next actions), `research-state.yaml` (back to OBSERVE) |

---

## 7. Recommended Artifact File Set

### Core state files (always present)

| File | Role | Updated by |
|------|------|-----------|
| `research-state.yaml` | Control panel. Current phase, active hypotheses, king, trajectory. | Every stage |
| `findings.md` | Knowledge accumulator. What we've learned, key numbers, lessons. | REFLECT |
| `research-log.md` | Append-only timeline. One row per significant action. | Every stage |

### Orientation artifact (outer loop state snapshot)

| File | Role | Created by |
|------|------|-----------|
| `experiments/situation.yaml` | Machine-readable snapshot: king, gap, best model, blockers, budget, recommended next hypothesis with reasoning. Overwritten each ORIENT cycle. | ORIENT |

### Per-study artifacts

| File | Role | Created by |
|------|------|-----------|
| `experiments/{slug}/study.yaml` | Study definition: pipeline, params, budget, criteria. | DESIGN |
| `experiments/{slug}/tracker.yaml` | Study execution manifest: which trials planned, which completed, which failed, which pending. Machine-readable, updated by inner loop. Enables resume after interruption. | Inner loop (updated per trial) |
| `experiments/{slug}/analysis.md` | Results comparison, hypothesis verdict. | ANALYZE |
| `experiments/{slug}/decision.yaml` | Outer-loop decision record: continue / narrow / expand / archive / promote. Machine-consumable. Links to next study or archive entry. | REFLECT |

**Why `tracker.yaml` is critical**: Without a study-level execution manifest, recovering from interruption requires scanning all `runs/` directories and inferring which belong to this study. For batch HPO with 16 trials, or RL pipelines with rollout→reward→train chains, this becomes fragile. The tracker is the source of truth for "what was planned, what's done, what's next."

Example `tracker.yaml`:
```yaml
_schema: StudyTracker
_schema_version: "1"
study_name: h8_entropy_selection
status: active  # designed | active | concluded
planned_trials:
  - step: score_samples
    trial_id: null  # assigned at launch
    status: pending  # pending | running | completed | failed
  - step: train_hard_30pct
    trial_id: "h8_hard30__20260411T040000Z"
    status: completed
    result_kl: 0.1085
  - step: train_hard_50pct
    trial_id: null
    status: pending
  - step: train_baseline_80k
    trial_id: "h8_baseline__20260411T060000Z"
    status: running
budget_spent_usd: 18.50
budget_remaining_usd: 41.50
last_updated: "2026-04-11T08:00:00Z"
```

**Why `decision.yaml` is critical**: The REFLECT stage currently only updates prose files (findings.md, research-log.md). The decision itself — "archive H8, activate H9" or "promote checkpoint X to candidate" — is not captured as a machine-readable artifact. Without it, a future session or automated process can't programmatically determine "what was decided and what comes next."

Example `decision.yaml`:
```yaml
_schema: Decision
_schema_version: "1"
study_name: h8_entropy_selection
decided_at: "2026-04-12T10:00:00Z"
verdict: iterate  # archive | iterate | promote | deploy
reasoning: "Hard-30% beats baseline by 4% — entropy selection works. But still 2% behind king. Combine with TAD for H9."
actions:
  - type: archive_hypothesis
    target: H8
    destination: docs/hypothesis-archive.yaml
  - type: activate_hypothesis
    target: H9
    note: "H9 = H8 entropy selection + TAD loss + mixed alpha=0.9"
  - type: promote_artifact
    artifact_id: "sn97/checkpoint/h8_hard30/best@v1"
    from_state: raw
    to_state: candidate
next_study: h9_entropy_tad
```

### Per-trial artifacts (inner loop)

| File | Role | Created by |
|------|------|-----------|
| `runs/{trial_id}/config.json` | Resolved trial configuration. | Inner loop: CREATE |
| `runs/{trial_id}/status.json` | Current lifecycle state. | Inner loop: all stages |
| `runs/{trial_id}/result.json` | Canonical trial result (source of truth). | Inner loop: COLLECT |
| `runs/{trial_id}/manifest.json` | Lineage: input/output artifact edges. | Inner loop: COLLECT |
| `runs/{trial_id}/postmortem.json` | Exit capture: logs, cost, failure reason. | Inner loop: COLLECT |

### Archives (rotation targets)

| File | Role |
|------|------|
| `docs/hypothesis-archive.yaml` | Concluded hypotheses (from research-state.yaml) |
| `docs/experiment-archive.yaml` | Old trajectory entries (from research-state.yaml) |
| `docs/reflection-archive.md` | Previous outer-loop reflections |

### Registry (artifact promotion)

| File | Role |
|------|------|
| `registry.json` | Promoted model registry: candidates, benchmarked, deployable |

### Templates (in rig package)

| File | Role |
|------|------|
| `templates/study.yaml` | Study definition template |
| `templates/analysis.md` | Analysis report template |
| `templates/hypothesis.yaml` | Hypothesis entry template |

---

## 8. Recommended Directory Structure

```
sn97/                              # Task repo
├── research-state.yaml            # Control panel (outer loop state)
├── findings.md                    # Knowledge accumulator
├── research-log.md                # Append-only timeline
├── CLAUDE.md                      # Project instructions + conductor config
│
├── experiments/                   # Studies + outer-loop state
│   ├── situation.yaml             # Current research position (ORIENT output, overwritten each cycle)
│   └── {hypothesis_slug}/
│       ├── study.yaml             # Study definition (DESIGN output)
│       ├── tracker.yaml           # Execution manifest: planned/done/pending trials (inner loop, continuous)
│       ├── analysis.md            # Results + verdict (ANALYZE output)
│       └── decision.yaml          # Outer-loop decision: archive/iterate/promote (REFLECT output)
│
├── runs/                          # One dir per trial (inner loop output)
│   └── {trial_id}/
│       ├── config.json            # Trial config
│       ├── status.json            # Lifecycle state
│       ├── result.json            # Canonical result
│       ├── manifest.json          # Lineage edges
│       └── postmortem.json        # Exit capture
│
├── registry.json                  # Promoted model registry
│
├── src/                           # Training, eval, data scripts
│   ├── train_distill_*.py
│   ├── eval_local.py
│   ├── method_distillation.py     # rig MethodAdapter
│   └── ...
│
├── literature/                    # Stable references
├── news/discord-intel/            # Competition intelligence
├── docs/                          # Archives, plans, specs
│   ├── hypothesis-archive.yaml
│   ├── experiment-archive.yaml
│   ├── reflection-archive.md
│   └── experiment-lifecycle.md    # This document
│
├── data/                          # Training data (gitignored)
├── to_human/                      # Reports
└── requirements.txt               # includes rig
```

**Key principle**: The directory structure IS the workflow. Reading these files tells you the full state:
- `research-state.yaml` → active hypotheses, current king, trajectory
- `experiments/situation.yaml` → why we're working on the current hypothesis, what the gap is
- `experiments/{slug}/study.yaml` → what the current study plans to do
- `experiments/{slug}/tracker.yaml` → which trials are done/pending/failed (resumable)
- `experiments/{slug}/decision.yaml` → what was decided after the last study (machine-readable)
- `runs/{trial_id}/result.json` → per-trial canonical result
- `registry.json` → which models are promoted to candidate/benchmarked/deployable
- `findings.md` → accumulated knowledge and lessons

---

## 9. Review of Current Agent Skill / Control Plane Design

The spec's Section 17 defines the skill as:
- **Position**: Above application layer, reads state, makes decisions, invokes commands
- **Responsibilities**: State reading, king checking, trial launching, artifact promotion
- **Commands**: `rig status`, `rig launch`, `rig eval`, `rig promote`, etc.

### What's correct

1. **Position is right** — the skill is a control plane, not business logic
2. **State sources are right** — yaml, W&B, arbos API, R2, runs/
3. **Shared skill with repo-specific config is right** — SKILL.md in rig, config in task repo
4. **Commands are reasonable** — status, launch, eval, promote are real operations

### What needs revision

1. **Missing the outer loop.** The commands are all inner-loop operations (launch, collect, eval). The outer loop (observe, orient, hypothesize, design, analyze, reflect) is not represented. The conductor must drive BOTH loops.

2. **No "what next?" command.** BMAD's `bmad-help` answers "where am I and what should I do next?" The current command list doesn't have an equivalent. `rig status` reports state but doesn't recommend action. The bare `rig` command (no subcommand) should be the conductor: read state → recommend next action.

3. **Missing study lifecycle.** The commands operate on individual trials, not on studies. There's no `rig design` to create a study, no `rig analyze` to compare study results, no `rig reflect` to update findings.

4. **The decision tree is in CLAUDE.md, not in the skill.** The autoresearch decision tree ("Is Discord intel current? → Check king → Check hypotheses → ...") should be part of the conductor skill, not embedded in project instructions. The skill should encode the outer loop logic.

### Recommended revision

Replace the flat command list with conductor + operations:

**Conductor** (outer loop — `/rig`):
```
/rig                  # Read state, determine phase, recommend next action
```
The conductor reads `situation.yaml`, `tracker.yaml`, `research-state.yaml` and proposes the next outer-loop action. It delegates execution to operation skills.

**Outer-loop operations** (produce research artifacts):
```
/rig-observe          # Check king + Discord + rules → update research-state.yaml
/rig-orient           # Synthesize position → write situation.yaml
/rig-design           # Write study.yaml for active hypothesis
/rig-analyze <study>  # Compare study results → write analysis.md
/rig-reflect          # Update findings → write decision.yaml
```

**Inner-loop operations** (execute platform machinery):
```
/rig-trial launch <study>   # Launch a trial from study/tracker
/rig-trial status <id>      # Check trial lifecycle state
/rig-trial collect <id>     # Collect results + R2 upload + destroy
/rig-eval <model>           # Run benchmark eval
/rig-promote <artifact>     # Move artifact through promotion states
/rig-compare <study>        # W&B cross-trial comparison
/rig-study status <study>   # Study-level status from tracker.yaml
```

Inner-loop operations can be invoked by the conductor, by a human directly, or by automation (batch HPO scheduler). They don't need outer-loop context — they operate on their own input contracts.

---

## 10. Distillation / SFT / RL Compatibility

### What's universal (same across all methods)

| Component | Why universal |
|-----------|-------------|
| Outer loop (OODA cycle) | All methods follow: observe → hypothesize → experiment → analyze → reflect |
| Study definition format | All studies have: hypothesis, pipeline, budget, criteria |
| Trial lifecycle | All trials: create → prepare → launch → run → collect |
| Artifact promotion | All methods produce checkpoints that get promoted |
| W&B tracking schema (base) | All methods log: trial_id, objective, cost, state |
| Postmortem capture | All methods need failure classification and cost tracking |
| Comparison / analysis | All methods compare results against baseline and king |

### What must be method-specific

| Component | Why method-specific | Where it lives |
|-----------|-------------------|---------------|
| **Training script** | Different loops (KL vs CE vs policy gradient) | `src/train_*.py` in task repo |
| **Search space** | Different params per method | `MethodAdapter.get_search_space()` |
| **Eval logic** | KL vs multi-task vs reward | `src/eval_*.py` in task repo |
| **Study pipeline steps** | Distillation is train→eval. RL is rollout→reward→train→eval. | `study.yaml` pipeline section |
| **Artifact types** | Distillation: full checkpoint. SFT: LoRA adapter. RL: policy + rollouts. | `MethodAdapter` |
| **W&B extension fields** | teacher/student vs base_model vs policy/reward | `MethodAdapter.get_wandb_extension()` |
| **Deploy gate criteria** | KL threshold vs multi-env Pareto vs reward threshold | Task repo config |

### Where the skill/lifecycle splits

The outer loop (OODA cycle) is **identical** across methods. The inner loop's Execution lifecycle is **identical** across methods. The difference is **inside the Execution** — what the training script does, what artifacts it produces, what the eval measures. This is handled by the `MethodAdapter` protocol, not by the lifecycle or skill system.

**Therefore**: One conductor skill, one lifecycle model, one set of file artifacts. Method-specific behavior is encapsulated in MethodAdapters and training scripts, not in the workflow.

---

## 11. Recommended Implementation Order

### Phase 1: Conductor SKILL.md + operation skill stubs

Write the conductor skill and define the operation skill interfaces:

- **Conductor** (`rig/skills/rig/SKILL.md`): outer-loop decision tree, state reading protocol, delegation to operations
- **Operation stubs** (`rig/skills/rig-observe/SKILL.md`, `rig/skills/rig-trial/SKILL.md`, etc.): input/output contracts, invocation patterns

The conductor is a prompt, not a program. Operation skills are prompts that describe what to read, what to do, what to write.

**Deliverables**: `rig/skills/rig/SKILL.md`, `rig/skills/rig-{observe,orient,design,analyze,reflect,trial,eval,promote}/SKILL.md`

### Phase 2: Templates for all stage artifacts

Create templates for every file artifact in the lifecycle:

- `rig/templates/situation.yaml` — ORIENT output
- `rig/templates/study.yaml` — DESIGN output
- `rig/templates/tracker.yaml` — inner-loop execution manifest
- `rig/templates/analysis.md` — ANALYZE output
- `rig/templates/decision.yaml` — REFLECT output

**Deliverables**: 5 template files in `rig/templates/`

### Phase 3: Wire to sn97

Update sn97's CLAUDE.md to reference the conductor skill. Replace the inline autoresearch decision tree with a reference to the conductor. Add project-specific config (W&B project, king API, method family).

**Deliverable**: Updated `sn97/CLAUDE.md`

### Phase 4: Exercise with H8

Run H8 (entropy selection) through the full lifecycle using the conductor and operation skills. Validate that every stage produces its expected artifact and gates work.

**Deliverable**: Completed `experiments/h8_entropy_selection/` with `study.yaml` + `tracker.yaml` + `analysis.md` + `decision.yaml`

---

## 12. Side Investigations

Side investigations are bounded, isolated inquiries that run alongside the mainline hypothesis pipeline without disrupting it. They formalize the ad-hoc pattern demonstrated by the competitor checkpoint forensics audit (2026-04-12).

### 12.1 What Side Investigations Are NOT

- **Not hypotheses.** They do not enter research-state.yaml or the outer-loop OODA cycle.
- **Not studies.** They have no study.yaml, no tracker.yaml, no analysis.md.
- **Not mainline work.** The conductor never prioritizes them over active hypotheses.

### 12.2 Artifact Structure

Each investigation lives in `experiments/side_investigations/{slug}/`:

```
experiments/side_investigations/{slug}/
  investigation.yaml    # Definition: question, budget, checklist, conclusion
  findings.md           # Running findings (≤100 lines)
  data/                 # Raw data: config diffs, comparison tables, scripts
```

The `investigation.yaml` template is at `templates/investigation.yaml`.

### 12.3 Source of Truth

Investigation status is discovered from the filesystem by globbing `experiments/side_investigations/*/investigation.yaml` and reading the `status` field. No duplication into research-state.yaml.

### 12.4 Mainline Protection Rules

| Rule | Enforcement |
|------|-------------|
| Budget hard-capped | `budget.max_hours` and `budget.max_cost_usd` in investigation.yaml |
| Deadline mandatory | `budget.deadline` (default: started + 2 days) |
| No mainline writes | Side investigations never touch research-state.yaml hypotheses, findings.md, or `experiments/{hypothesis_slug}/` |
| Promotion requires triage | Useful findings create an ideas-inbox entry. Never directly create a hypothesis. |
| Max 2 active | Cannot start a third until one concludes |
| Conductor passive | Reports status but never prioritizes over mainline |

### 12.5 Types

| Type | Purpose | Minimum Checklist Pattern |
|------|---------|--------------------------|
| `forensics` | Config/model compatibility analysis | Config diff, weight analysis, smoke test, compatibility verdict |
| `infra_probe` | Platform/cost exploration | Availability check, pricing comparison, calibration smoke, verdict |
| `literature_deep_dive` | Focused literature/technique research | Source survey, applicability assessment, feasibility estimate |

### 12.6 Lifecycle Integration

- **`/rig` conductor**: Discovers active investigations via filesystem glob. Reports count in status output. Never recommends working on them over mainline.
- **`/rig-observe`**: Checks `conclusion.revisit_trigger` on concluded/archived investigations against new intel. Reports matches informatively (never auto-reopens).
- **Starting**: Human request or conductor recommendation from ideas-inbox `type: forensics` entry. Requires human approval.
- **Concluding**: Investigation fills `conclusion` section in investigation.yaml. If useful, creates ideas-inbox entry via normal triage.

---

## 12b. Deep Research Skill (`/rig-research`)

The `/rig-research` skill provides Gemini-powered deep research as a disciplined auxiliary tool, not a free-running background process.

### 12b.1 Core Contract

- **Input**: A research question (free text or `--ref` to an ideas-inbox/memo item)
- **Output**: Full text in `literature/{topic-slug}.md` (YAML frontmatter) + pointer memo in `memos/`
- **External dependency**: Gemini CLI
- **Never modifies mainline artifacts** (research-state.yaml, findings.md, tracker.yaml)

### 12b.2 Lifecycle Integration

The skill connects at three points — all as proposals requiring human approval, never as auto-triggers:

| Lifecycle stage | When proposed | Trigger condition |
|----------------|---------------|-------------------|
| `/rig-orient` | During situation synthesis | Knowledge gap identified + no existing literature file |
| `/rig-observe` | During intel scan | Discord reveals unfamiliar technique with no literature |
| `/rig-reflect` (triage) | During ideas-inbox review | Hot idea lacks sufficient info to promote |

### 12b.3 Output Routing

Research results enter the mainline exclusively through the memo/triage pipeline:

```
/rig-research → literature/{topic}.md (permanent reference)
             → memos/{date}-{slug}.md (pointer, status=captured)
             → [/rig-reflect 3e] triaged → promoted to ideas-inbox or findings.md
             → [/rig-reflect 3d] ideas-inbox → promoted to hypothesis
```

### 12b.4 Mainline Protection

- Conductor never auto-invokes; always proposes with "Approval required"
- Conductor does not wait for research completion before recommending mainline work
- If Gemini is unavailable: skill reports failure, suggests manual research, no retry
- Research output is pre-knowledge until triaged — same status as any captured memo

---

## 13. Risks and Failure Modes

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Over-engineering the lifecycle | Medium | Medium | Start with SKILL.md (documentation), not code. If it's too rigid, relax it. |
| Conductor skill becomes stale | Medium | Low | The skill reads state files, not hardcoded state. It stays current by reading current files. |
| Templates too rigid for novel experiments | Low | Medium | Templates have optional sections. Unknown experiment types can use minimal template. |
| Two-loop model confuses users | Low | Low | The outer loop IS the existing autoresearch workflow, just formalized. Users already do this intuitively. |
| File artifacts become bureaucratic overhead | Medium | Medium | Only create artifacts that are actually read by a subsequent step. No artifact for artifact's sake. |
| Side investigations hijack mainline attention | Low | Medium | Max 2 active, hard budget/deadline caps, conductor never prioritizes over mainline. |
| Gemini research produces low-quality or hallucinated content | Medium | Low | Output is pre-knowledge (captured memo) until human-triaged. Never auto-promoted to findings or hypotheses. |

---

## 14. Final Recommendation

**Build a conductor skill (`/rig`) for the outer loop plus reusable operation skills for the inner loop, connected by file artifacts at every stage boundary.**

- **Outer loop**: OBSERVE → ORIENT → HYPOTHESIZE → DESIGN → [inner loop] → ANALYZE → REFLECT
- **Inner loop**: Object lifecycles (Context, Execution, Artifact) from rig platform, driven by operation skills
- **Skill system**: One conductor for the outer loop (`/rig`), reusable operations for the inner loop (`/rig-trial`, `/rig-eval`, `/rig-promote`, etc.). Conductor owns what/why; operations own how. Operations are independently invocable by conductor, human, or automation.
- **File artifacts**: `situation.yaml` (ORIENT), `study.yaml` (DESIGN), `tracker.yaml` (execution progress), `analysis.md` (ANALYZE), `decision.yaml` (REFLECT), `result.json` (per-trial), `registry.json` (promotion). Every phase transition is file-mediated — "read the repo = know the state."
- **Method compatibility**: One lifecycle for all methods. Differences handled by MethodAdapters inside the inner loop, not by the skill system or lifecycle model.

The conductor and operations are SKILL.md files (prompt/instruction sets), not Python programs. The conductor reads state files, applies the decision tree, recommends actions, and delegates to operation skills for execution. Operations read their own input contracts and produce their own output artifacts.

**Start with Phase 1: write the conductor SKILL.md and operation skill stubs.** Templates follow. Then exercise with H8.
