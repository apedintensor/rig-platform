# Skill System Design Spec

**Date**: 2026-04-10 (updated: 10-skill system with /rig-hpo)
**Status**: Design spec — SKILL.md files rebuilt from this spec
**Input**: lifecycle-and-skill-design.md, re-architecture-spec.md, dev-workflow.md

---

## 1. Purpose

Define the skill system contracts so that SKILL.md files can be written (or rewritten) with confidence that they compose correctly, handle all edge cases, and cover the full lifecycle.

This spec answers:
- How many skills and why each one exists
- What each skill reads, writes, and never touches
- How skills delegate to each other
- How skills handle errors, interruptions, and resumption
- What's shared (rig) vs project-specific (task repo)
- How skills compose for batch HPO and multi-step RL

---

## 2. Skill Inventory

### 2.1 Why these skills, not others

| Skill | Exists because | Would break if merged into conductor |
|-------|---------------|-------------------------------------|
| `/rig` | Single entry point — "where am I, what next?" | N/A — this IS the conductor |
| `/rig-observe` | Checks external state (APIs, Discord) | No — but kept separate for reuse in cron/scheduled tasks. |
| `/rig-orient` | Produces `situation.yaml` — heaviest synthesis step | Yes — too much context aggregation to inline. |
| `/rig-design` | Produces `study.yaml` + `tracker.yaml` — needs literature + method adapter | Yes — requires domain knowledge and human approval gate. |
| `/rig-hpo` | HPO ask/tell/status/resume — dynamic trial creation, Vizier/Optuna bridge | **Must be separate** — manages HPO state machine, called in loops, must support batch and resume. Cannot be inside /rig-design (design creates the study, HPO drives it) or /rig-trial (trial runs one trial, HPO orchestrates many). |
| `/rig-analyze` | Produces `analysis.md` — comparison logic | Benefits from template structure. |
| `/rig-reflect` | Produces `decision.yaml` — updates 4 files atomically | Yes — touches findings, state, log, archive. |
| `/rig-trial` | Inner-loop trial lifecycle — launch/status/collect/resume | **Must be separate** — called in loops by HPO, called concurrently, called by automation. |
| `/rig-eval` | Modal benchmark eval — independent GPU workload | **Must be separate** — called independently of any study context. |
| `/rig-promote` | Artifact state machine — registry updates | **Must be separate** — called by reflect, by human directly, by deploy gate. |

| `/rig-memo` | Captures ideas, papers, references without polluting mainline | No — utility skill, independent of any research phase |
| `/rig-report` | Renders project state into browsable HTML reports | No — read-only utility, independent of any research phase |
| `/rig-research` | Runs deep research via Gemini CLI, stores in literature/ + memo pointer | No — utility with external dep, independent of research phase |

**Candidates NOT included as separate skills:**
- `/rig-compare` — W&B comparison. Part of `/rig-analyze`.
- `/rig-study` — Study status. Part of `/rig-hpo status` + `/rig-trial resume`.
- `/rig-deploy` — Not a skill — it's a manual checklist. The skill can't submit on-chain.

### 2.2 Skill classification

| Type | Skills | Invoked by | Needs full research context? |
|------|--------|-----------|----------------------------|
| **Conductor** | `/rig` | Human, session start | Yes — reads all state files |
| **Outer-loop ops** | `/rig-observe`, `/rig-orient`, `/rig-design`, `/rig-analyze`, `/rig-reflect` | Conductor, or human directly | Partial — each reads specific files |
| **Inner-loop ops** | `/rig-hpo`, `/rig-trial`, `/rig-eval`, `/rig-promote` | Conductor, human, automation, other agents | No — reads only its input contract |
| **Utility** | `/rig-memo`, `/rig-report`, `/rig-research` | Human directly (research also conductor-proposed with approval) | No — memo writes to memos/; report writes to to_human/; research writes to literature/ + memos/ |

---

## 3. Per-Skill Contracts

### 3.1 `/rig` — Conductor

**Purpose**: Read state, determine phase, recommend next action.

| Aspect | Detail |
|--------|--------|
| **Reads** | `research-state.yaml`, `experiments/situation.yaml`, `findings.md` (first 50 lines), `research-log.md` (last 5 entries), `experiments/*/tracker.yaml` (active studies) |
| **Writes** | Nothing. The conductor recommends; operations write. |
| **Delegates to** | Any operation skill, based on decision tree |
| **Human gate** | No — conductor only recommends. Human decides whether to follow. |
| **Error handling** | If state files missing, report what's missing and suggest creating them. |

**Decision tree outputs** (one of):
```
→ "Run /rig-observe" (intel stale)
→ "Run /rig-orient" (no situation.yaml this session)
→ "Formulate hypothesis" (no active hypothesis)
→ "Run /rig-design H8" (hypothesis approved, no study yet)
→ "Run /rig-trial launch h8" (study exists, trials pending)
→ "Run /rig-trial collect <id>" (trial completed, not collected)
→ "Run /rig-analyze h8" (all trials done, no analysis)
→ "Run /rig-reflect h8" (analysis done, no decision)
→ "Run /rig-observe" (decision done, start next cycle)
```

**Key constraint**: The conductor NEVER executes operations itself. It reads state, determines phase, and tells the human (or agent) which operation to invoke. This keeps the conductor stateless and idempotent.

---

### 3.2 `/rig-observe` — Check Competition State

| Aspect | Detail |
|--------|--------|
| **Reads** | `research-state.yaml` (target.current_king, project.last_discord_intel) |
| **External** | arbos API (`api.arbos.life`), Discord channel |
| **Writes** | `research-state.yaml` (target section, last_discord_intel), `news/discord-intel/{date}.md` |
| **Also updates** | `literature/sn97-competition-rules.md` if rules changed |
| **Delegates to** | Nothing |
| **Human gate** | No |
| **Idempotent** | Yes — safe to run multiple times |
| **Error handling** | If API fails, fall back to local state with stale warning |

**Completion criteria**:
- [ ] King status checked
- [ ] Discord intel ≤24h old
- [ ] `research-state.yaml` target section current
- [ ] `research-log.md` entry appended

---

### 3.3 `/rig-orient` — Synthesize Research Position

| Aspect | Detail |
|--------|--------|
| **Reads** | `research-state.yaml`, `findings.md`, `research-log.md` (last 10), W&B (`wandb_query.py --compare`), R2 inventory, `experiments/*/decision.yaml` (previous decisions) |
| **Writes** | `experiments/situation.yaml` (overwritten each time) |
| **Delegates to** | Nothing (may shell out to `wandb_query.py` for comparison data) |
| **Human gate** | No — but human should review the situation before proceeding |
| **Idempotent** | Yes — overwrites situation.yaml |
| **Error handling** | If W&B unreachable, write situation.yaml with `w&b_status: unavailable` and note in gap_analysis |

**Completion criteria**:
- [ ] `situation.yaml` written with all required fields
- [ ] King KL on our eval included (not just arbos number)
- [ ] Gap calculated on consistent eval
- [ ] `research-log.md` entry appended

---

### 3.4 `/rig-design` — Write Study Definition

| Aspect | Detail |
|--------|--------|
| **Reads** | `research-state.yaml` (hypothesis), `experiments/situation.yaml`, `findings.md`, `literature/`, method adapter |
| **Writes** | `experiments/{slug}/study.yaml`, `experiments/{slug}/tracker.yaml` (initialized) |
| **Delegates to** | Nothing |
| **Human gate** | **Yes** — human must approve study before execution |
| **Idempotent** | Yes — can regenerate study.yaml |
| **Error handling** | If hypothesis not found in state, report and stop |

**Completion criteria**:
- [ ] `study.yaml` has testable prediction
- [ ] `study.yaml` has pipeline with all steps
- [ ] `study.yaml` has budget cap
- [ ] `study.yaml` has success AND failure criteria
- [ ] `study.yaml` includes control/baseline run
- [ ] `tracker.yaml` initialized with all trials as `pending`
- [ ] Human approved
- [ ] `research-log.md` entry appended

---

### 3.5 `/rig-hpo` — HPO Study Orchestration

| Aspect | Detail |
|--------|--------|
| **Reads** | `experiments/{study}/study.yaml` (search space), `experiments/{study}/tracker.yaml` (past results), `runs/{id}/result.json` (for tell) |
| **Writes** | `experiments/{study}/tracker.yaml` (append new trials, update results) |
| **External** | Vizier bridge (`src/vizier_bridge.py`), Optuna study (SQLite) |
| **Delegates to** | `/rig-trial launch` after `ask`, `/rig-eval` optionally |
| **Human gate** | No — HPO operates within approved study budget |
| **Idempotent** | `ask` — no (creates new trial entry). `tell` — idempotent. `status` — yes. `resume` — yes. |

**Sub-commands**:

| Command | Action | HPO Signal Rule |
|---------|--------|----------------|
| `ask <study>` | Get params from Vizier, create trial entry in tracker | N/A |
| `tell <study> <trial_id>` | Report objective to Vizier/Optuna | COMPLETE→report, OOM/NaN→inf, INFRA_FAIL→exclude |
| `status <study>` | Show progress, best trial, convergence | N/A |
| `resume <study>` | Find interrupted HPO, resume ask/tell loop | N/A |

**Dynamic tracker.yaml**: HPO `ask` appends new trial entries to `tracker.yaml.planned_trials`. The list grows during the study. This is different from fixed_pipeline studies where all steps are known upfront. `tracker.yaml.study_type` must be `hpo` to signal this behavior.

**Convergence stall**: If no improvement in last 5 trials, flag `convergence_stall: true` in tracker and recommend early stop.

---

### 3.6 `/rig-trial` — Trial Lifecycle

| Aspect | Detail |
|--------|--------|
| **Reads** | `experiments/{study}/study.yaml`, `experiments/{study}/tracker.yaml`, `runs/{id}/` |
| **Writes** | `experiments/{study}/tracker.yaml` (updated), `runs/{id}/config.json`, `runs/{id}/status.json`, `runs/{id}/result.json`, `runs/{id}/manifest.json`, `runs/{id}/postmortem.json` |
| **External** | Backend APIs (Vast, Modal, Spartan), R2, W&B |
| **Delegates to** | `rig.backend.get_backend()` (Python), method adapter for command building |
| **Human gate** | No — fully automated |
| **Idempotent** | `launch` — no (creates new trial). `status` — yes. `collect` — idempotent (won't re-collect). `resume` — yes. |

**Sub-commands**:

| Command | Reads | Writes | Can fail? | Retry? |
|---------|-------|--------|-----------|--------|
| `launch <study>` | tracker (next pending) | tracker (→running), runs/{id}/config.json | Yes (no instances) | Yes (try different offer) |
| `status <id>` | runs/{id}/status.json, backend | Nothing (informational) | No | N/A |
| `collect <id>` | backend (files), W&B | runs/{id}/result.json, manifest.json, postmortem.json, tracker (→completed/failed), R2 upload | Yes (SCP fail, R2 fail) | Yes |
| `resume <study>` | tracker (find interrupted) | Depends on state found | No | N/A |

**CRITICAL INVARIANT**: `collect` reads declared output artifacts from `study.yaml` pipeline step, not a hardcoded list. Different execution types produce different artifacts:

| Execution Type | Declared Outputs | Verify Before Destroy |
|---------------|-----------------|----------------------|
| TRAIN | checkpoint (model.safetensors + config) | model.safetensors in R2 |
| EVAL | eval_result.json | result.json written |
| DATA_PREP | processed dataset (parquet/jsonl) | dataset file in R2 or local |
| ROLLOUT | rollout dataset (jsonl) | rollout file in R2 |

If ANY declared output artifact fails to upload/save, keep instance alive and report error. Never destroy an instance with uncollected declared artifacts.

**Completion criteria per trial**:
- [ ] `result.json` exists with valid objective
- [ ] `manifest.json` exists with input/output lineage
- [ ] `postmortem.json` captured
- [ ] All declared output artifacts verified (not just model.safetensors)
- [ ] Backend instance destroyed (only after artifact verification)
- [ ] `tracker.yaml` updated

---

### 3.7 `/rig-eval` — Benchmark Evaluation

| Aspect | Detail |
|--------|--------|
| **Reads** | Model path (HF ID or R2 URI), benchmark config (hardcoded: king_watch_120_v2) |
| **Writes** | W&B run in `sn97-quick-eval`, optionally `runs/{id}/eval_result.json` |
| **External** | Modal (GPU compute), arbos API (king detection) |
| **Delegates to** | `modal run src/quick_eval/modal_eval.py::eval_student` |
| **Human gate** | No |
| **Idempotent** | Yes — re-running produces same result (deterministic eval) |
| **Error handling** | Modal function failure → report error, suggest retry |

**Completion criteria**:
- [ ] Eval result includes mean KL, std, CI, comparison vs king
- [ ] Result logged to W&B
- [ ] `research-log.md` entry appended

**Cost**: ~$0.07-0.09 per model, ~35s scoring time.

---

### 3.8 `/rig-analyze` — Compare Study Results

| Aspect | Detail |
|--------|--------|
| **Reads** | `experiments/{study}/study.yaml` (pipeline with `compare`/`evaluates` declarations, criteria), `experiments/{study}/tracker.yaml` (completed trials), `runs/{id}/result.json` for each trial |
| **Writes** | `experiments/{study}/analysis.md` |
| **Delegates to** | Nothing (may shell out to `wandb_query.py --compare`) |
| **Human gate** | No — but human should review analysis before reflecting |
| **Idempotent** | Yes — regenerates analysis.md |
| **Error handling** | If not all trials complete, report which are missing and analyze available results as partial |

**Comparison semantics** (see `docs/comparison-semantics.md`):
- Reads `compare` field per pipeline step: `none | provisional | authoritative`
- Filters to `compare != none` for comparison table; `compare == none` steps only in cost summary
- Applies metric precedence: `authoritative > provisional` via `evaluates` mapping
- Source column in table: "benchmark" or "holdout"

**Completion criteria**:
- [ ] Comparison declarations read from study.yaml (`compare` + `evaluates`)
- [ ] Comparison table includes all comparison-eligible (compare != none) variants + baseline + king
- [ ] Metric precedence applied (authoritative supersedes provisional)
- [ ] Source column annotated (benchmark / holdout)
- [ ] Success/failure criteria from study.yaml applied
- [ ] Verdict stated: confirmed / rejected / inconclusive
- [ ] `analysis.md` written
- [ ] `research-log.md` entry appended

---

### 3.9 `/rig-reflect` — Record Decision

| Aspect | Detail |
|--------|--------|
| **Reads** | `experiments/{study}/analysis.md`, `findings.md`, `research-state.yaml` |
| **Writes** | `experiments/{study}/decision.yaml`, `findings.md` (updated), `research-state.yaml` (hypothesis status), `research-log.md` (appended), `docs/hypothesis-archive.yaml` (if archiving) |
| **Delegates to** | `/rig-promote` if verdict is "promote" |
| **Human gate** | **Yes** — human reviews decision before it's written |
| **Idempotent** | No — appends to log, modifies state. Should only run once per study. |
| **Error handling** | If analysis.md missing, report and stop |

**Completion criteria**:
- [ ] `decision.yaml` written with verdict + actions + next_study
- [ ] `findings.md` updated with key lesson
- [ ] Hypothesis status resolved in `research-state.yaml`
- [ ] Git committed
- [ ] `research-log.md` entry appended

---

### 3.10 `/rig-promote` — Artifact Promotion

| Aspect | Detail |
|--------|--------|
| **Reads** | `registry.json`, artifact in R2 |
| **Writes** | `registry.json` (updated entry) |
| **Delegates to** | `/rig-eval` if promoting to BENCHMARKED (need benchmark first) |
| **Human gate** | **Yes for DEPLOYABLE → DEPLOYED** (irreversible). No for other transitions. |
| **Idempotent** | Yes — promoting to same state is a no-op |
| **Error handling** | If artifact not in R2, report and stop |

**Valid transitions**:
```
RAW → CANDIDATE           (auto or manual, if objective improves)
CANDIDATE → BENCHMARKED   (requires eval result)
BENCHMARKED → DEPLOYABLE  (requires deploy gate pass)
DEPLOYABLE → DEPLOYED     (HUMAN ONLY)
any → ARCHIVED            (manual)
```

---

### 3.11 `/rig-memo` — Capture Ideas and References

| Aspect | Detail |
|--------|--------|
| **Reads** | User-provided text or URL/filepath, `memos/` directory listing |
| **Writes** | `memos/{YYYY-MM-DD}-{slug}.md`, optionally `literature/{topic}.md` or `memos/attachments/{file}` |
| **Delegates to** | Nothing |
| **Human gate** | No — capture is always low-friction |
| **Idempotent** | No — each invocation creates a new memo |
| **Error handling** | If memos/ missing, create it. If URL fetch fails, report error, no partial memo. |

**Sub-commands**:

| Command | Action |
|---------|--------|
| `capture "text"` (default) | Quick idea capture → write memo with status=captured |
| `drop <url-or-path>` | Save full text to literature/ or attachments/, create pointer memo |
| `list` | Glob memos/, print table of active memos |

**Anti-bloat**: Individual memo max 50 lines. Active memo count warns at ≥15. Triage happens during `/rig-reflect` step 3e, not during capture.

**Classification**: Utility skill. Not outer-loop or inner-loop. Independently invocable by human at any time. The conductor mentions memo count in status output but never recommends `/rig-memo` — capture is always human-initiated.

---

### 3.12 `/rig-report` — Generate Human-Readable Reports

| Aspect | Detail |
|--------|--------|
| **Reads** | `research-state.yaml`, `findings.md`, `research-log.md`, `ideas-inbox.md`, `experiments/*/study.yaml`, `experiments/*/tracker.yaml`, `experiments/*/analysis.md`, `experiments/*/decision.yaml`, `experiments/side_investigations/*/investigation.yaml` |
| **Writes** | `to_human/*.html`, `to_human/experiments/*.html`, `to_human/_generated_at.yaml` |
| **Delegates to** | Nothing |
| **Human gate** | No — read-only rendering |
| **Idempotent** | Yes — same sources produce same output |
| **Error handling** | If to_human/ missing, create it. If source files missing, render page without that section. |

**Sub-commands**:

| Command | Action |
|---------|--------|
| `all` (default) | Regenerate all pages (incremental via _generated_at.yaml) |
| `{study}` | Regenerate single experiment page + refresh index |

**Pages**: index.html (dashboard), status.html (snapshot), findings.html (knowledge base), timeline.html (research log), experiments/{slug}.html (per-study detail).

**Anti-bloat**: Reports are NOT state. No skill reads from `to_human/` for decisions. Stale reports are informational. Old pages overwritten, not accumulated.

**Classification**: Utility skill. Independently invocable. The conductor notes report staleness in status output but never auto-triggers generation.

---

### 3.13 `/rig-research` — Deep Research via Gemini

| Aspect | Detail |
|--------|--------|
| **Reads** | Research question (argument), `findings.md` (context), `literature/` listing (dedup), `ideas-inbox.md` (if --ref used) |
| **Writes** | `literature/{topic-slug}.md` (full output with YAML frontmatter), `memos/{date}-{slug}.md` (pointer memo) |
| **External** | Gemini CLI |
| **Delegates to** | Nothing |
| **Human gate** | Yes for conductor-proposed. No for human-initiated. |
| **Idempotent** | No — each invocation creates new files |
| **Error handling** | If Gemini fails, report error, suggest manual research. No retry loop. |

**Invocation**:

| Mode | Example | Approval? |
|------|---------|-----------|
| Human-initiated | `/rig-research "dedup approaches for KD data"` | No |
| By idea reference | `/rig-research --ref I1` | No |
| Conductor-proposed | Conductor outputs recommendation, human approves | Yes |

**Output routing**: Full text → `literature/`. Pointer memo → `memos/` (status=captured). Results enter mainline only through `/rig-reflect` triage — never directly.

**Classification**: Utility skill with external dependency (Gemini CLI). Independently invocable by human. Conductor may propose but never auto-invokes.

---

## 4. Composition Patterns

### 4.1 Single study execution (normal path)

```
Human: /rig
  Conductor reads state → "Run /rig-observe"
Human: /rig-observe
  Updates king, Discord → "Done. Run /rig-orient"
Human: /rig-orient
  Writes situation.yaml → "Done. Run /rig-design H8"
Human: /rig-design H8
  Writes study.yaml + tracker.yaml → "Ready. Approve?" → Human approves
Human: /rig-trial launch h8
  Launches first pending trial → updates tracker
  ... (repeat for each trial) ...
Human: /rig-trial collect <id>
  Collects results, uploads R2, destroys instance
Human: /rig-eval <checkpoint>
  Runs Modal benchmark
Human: /rig-analyze h8
  Writes analysis.md
Human: /rig-reflect h8
  Writes decision.yaml, updates findings → "Done. Next cycle."
```

### 4.2 Batch HPO (automated inner loop)

```
Automation loop:
  for trial in study.planned_trials:
    /rig-trial launch <study>      # launches next pending
    poll until complete
    /rig-trial collect <id>        # collect + R2 + destroy
    /rig-eval <checkpoint>          # benchmark each
  /rig-analyze <study>             # compare all
```

Operations are invoked in a loop without conductor involvement. The conductor is only needed at the outer-loop boundaries (before first launch, after analysis).

### 4.3 RL multi-step pipeline

```
/rig-trial launch h10 (step: rollout_gen)     # generate rollouts
/rig-trial collect <rollout_id>
/rig-trial launch h10 (step: reward_score)    # score rewards
/rig-trial collect <reward_id>
/rig-trial launch h10 (step: grpo_train)      # RL training
/rig-trial collect <train_id>
/rig-eval <policy_checkpoint>                  # eval policy
```

Each step is a separate trial with its own config, result, and manifest. The tracker.yaml links them in order. Dependencies are expressed in study.yaml pipeline (step N's input is step N-1's output).

### 4.4 Resume after interruption

```
Human: /rig
  Conductor reads tracker.yaml → "Study h8 has 2 completed, 1 running, 2 pending"
  → "Run /rig-trial resume h8"
Human: /rig-trial resume h8
  Checks running trial → if backend instance still alive, poll status
  If completed but not collected → collect
  If failed and retryable → re-launch
  If pending → launch next
```

---

## 5. Shared vs Project-Specific

| Component | Lives in | Why |
|-----------|---------|-----|
| Conductor SKILL.md (framework) | `rig/skills/rig/` | Decision tree structure is universal |
| Conductor config (policy) | Task repo CLAUDE.md or `rig-config.yaml` | Decision tree VALUES are project-specific (king API, method family, deploy criteria) |
| Operation SKILL.md files | `rig/skills/rig-*/` | Operations are method-agnostic |
| Templates | `rig/templates/` | Artifact formats are universal |
| Method adapters | Task repo `src/method_*.py` | Training commands are method-specific |
| Eval scripts | Task repo `src/eval_*.py`, `src/quick_eval/` | Eval logic is task-specific |
| Deploy checklist | Task repo `DEPLOY_CHECKLIST.md` | Deploy criteria are task-specific |

### What a new task repo needs to add

To adopt the skill system, a new task repo (e.g., sn120) needs:
1. `pip install -e rig`
2. Copy `rig/skills/` to `.claude/skills/`
3. Write `src/method_sft.py` (or appropriate method adapter)
4. Write task-specific eval scripts
5. Initialize `research-state.yaml` with project-specific target/king
6. Set W&B project in env

The skills themselves are unchanged — only the method adapter and eval differ.

---

## 6. Error Handling Principles

1. **Skills never silently fail.** If a required file is missing, report it and stop.
2. **Skills never destroy data.** Backend instances are only destroyed after R2 upload is verified.
3. **Skills are resumable.** `tracker.yaml` enables resume after any interruption.
4. **Conductor never executes.** It recommends. This prevents the conductor from getting into a bad state.
5. **Operations are idempotent where possible.** `status`, `eval`, `orient`, `analyze` can be re-run safely. `launch` and `reflect` cannot (they create new state).
6. **Human gates are explicit.** Only 3 skills require human approval: `/rig-design` (study approval), `/rig-reflect` (decision approval), `/rig-promote` (deployment only).

---

## 7. Skill Rebuild Status

All 10 SKILL.md files have been rebuilt from this spec. Key improvements over the original 9-skill version:

1. **Conductor is read-only.** `/rig` only recommends — never executes operations.
2. **`/rig-hpo` is a first-class skill.** HPO ask/tell/status/resume is independent, not buried in /rig-design or /rig-trial.
3. **tracker.yaml supports dynamic HPO.** `study_type: hpo` enables dynamic trial creation via ask/tell.
4. **`/rig-trial collect` is artifact-declared.** Reads declared outputs from study.yaml, not hardcoded to training-only.
5. **Error handling defined per skill.** Each SKILL.md specifies failure modes and recovery.
6. **Composition patterns documented.** Batch HPO loop, RL multi-step, and resume patterns are in /rig-hpo and /rig-trial.
7. **Templates formally linked.** Each skill references its specific template path.

**Skills needing validation**: All 10 are first drafts — need dry-run rehearsal (dev-workflow Phase 3) to validate they compose correctly end-to-end.

---

## 8. Implementation Order

1. ~~**Review this spec** — human approves contracts~~ ✅ Done
2. ~~**Rebuild all 10 SKILL.md files** from spec~~ ✅ Done (conductor + 5 outer-loop + 4 inner-loop)
3. **Update templates** if contracts revealed gaps → dev-workflow Phase 1 remainder
4. **Dry-run rehearsal with H8** → dev-workflow Phase 3
5. **Live rehearsal** → dev-workflow Phase 4
6. **Gap fix** → dev-workflow Phase 5
7. **Capture lessons** → dev-workflow Phase 6
