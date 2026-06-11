# Design Guiding Principles — rig Platform Constitution

**Date**: 2026-04-10
**Purpose**: Long-lived principles that constrain future decisions. Not an implementation plan — a rulebook.

---

## 1. Executive Summary

This project has accumulated 11 design documents, 10 skills, 26 platform modules, 5 templates, and 102 tests in a single intensive session. The volume of design makes it easy to lose sight of *why* decisions were made. This document distills the handful of principles that must survive any future refactoring, feature addition, or v2 rewrite.

These principles were learned through actual failure (H7 checkpoint loss, conductor overreach, training-only collect, monolith skill coupling), not theoretical reasoning. They should be hard to override.

---

## 2. Why This Project Needs Explicit Principles

Three reasons:

1. **The project is agent-driven.** A new Claude session starts with zero memory of prior decisions. Without codified principles, each session reinvents conventions, drifts from prior choices, and introduces inconsistencies. Principles are the immune system against agent amnesia.

2. **The project spans multiple concerns.** Research methodology, platform engineering, HPO orchestration, cloud infrastructure, artifact management, competition intelligence — each pull the design in different directions. Principles resolve conflicts between these forces.

3. **The project has already drifted once.** Skills were built before their spec existed. The monorepo restructure happened mid-stream. A 3-file Vast lifecycle emerged organically. Principles prevent this class of drift by making the intended direction checkable.

---

## 3. What to Borrow, What Not to Borrow

### BMAD

| Borrow | Why |
|--------|-----|
| **File artifacts as stage boundaries** | The only reliable state persistence between agent sessions is files on disk. Chat context is ephemeral. Every meaningful decision must land in a file. |
| **Gates before phase transitions** | Prevents premature execution. The H7 checkpoint loss happened because collect didn't gate on R2 upload. BMAD's "don't proceed without the artifact" discipline prevents this. |
| **Conductor/navigator pattern** | A single "where am I, what next?" entry point prevents context loss at session start. |
| **Progressive context building** | Skills read only what they need, not the entire project state. This prevents prompt overload. |

| Don't Borrow | Why |
|--------------|-----|
| **Linear stage ordering** | ML research is cyclic. Results feed back to hypotheses. BMAD's one-directional flow doesn't fit. |
| **Persona-based agents** | Our skills are operation-based, not role-based. The "architect" vs "developer" distinction doesn't exist in research — the same agent does both. |
| **PRD/Story/Epic structure** | Experiments are not user stories. Hypotheses are not requirements. Forcing software delivery structure onto research creates bureaucracy without value. |
| **"Perfect plan before execution"** | Research requires exploration. Over-planning before running experiments wastes time on hypotheses that a single trial would invalidate. |

### Vertex AI / Google ML Engineering

| Borrow | Why |
|--------|-----|
| **Context / Execution / Artifact triad** | The right abstraction level. Contexts group work, Executions track compute, Artifacts track data. These three cover everything without over-modeling. |
| **Explicit lineage via events** | INPUT/OUTPUT edges between Executions and Artifacts prevent the "which dataset trained which model?" amnesia. manifest.json per trial is cheap and essential. |
| **Experiment ≠ Model Registry** | Exploration (many trials, most discarded) is separated from promotion (few models, all validated). Mixing them creates clutter. |
| **Schema versioning with optional fields** | New methods (RL, DPO) add fields without breaking old records. All fields optional except identity. |
| **Permissive state management** | Vertex doesn't enforce state transitions — the client manages semantics. This is right for research where edge cases abound. Strict state machines create friction. |

| Don't Borrow | Why |
|--------------|-----|
| **GRPC metadata server** | We have <1000 trials total. Local JSON + R2 is sufficient. A database service adds operational complexity for zero benefit at our scale. |
| **Managed Datasets / Endpoints** | Our data lives on HuggingFace or local disk. Our deployment targets are Chutes.ai and SN97 submission, not a generic serving platform. |
| **Pipeline DAG engine** | We don't need Kubeflow/TFX. The agent skill + human is the pipeline executor. Formal DAGs add complexity without reducing errors at our scale. |

### Orchestra / AI Research Skills

| Borrow | Why |
|--------|-----|
| **Skill library as modular capabilities** | Skills are reusable, composable units. A conductor orchestrates; skills execute. This decomposition is correct. |
| **Skills are instructions, not programs** | SKILL.md files are prompts that Claude follows, not Python code that Claude runs. This keeps skills maintainable and version-controlled as text. |

| Don't Borrow | Why |
|--------------|-----|
| **Multi-agent collaboration** | We have one agent (Claude) with one human. Multi-agent coordination adds complexity without a second agent to coordinate with. If this changes, revisit. |
| **Tool-centric rather than file-centric** | Orchestra skills often invoke tools directly. Our skills are file-driven — they read files, do work, write files. The file is the interface, not the tool call. |

---

## 4. Core Design Principles

### Principle 1: Files are the only truth

> **If it's not in a file, it didn't happen.**

Every decision, result, orientation, and plan must be persisted as a file in the repo. Chat context, W&B dashboards, and Optuna databases are mirrors or caches — not sources of truth.

This principle exists because Claude sessions are ephemeral. The next session starts with zero memory. The only way to transfer knowledge is through files.

**Implication**: Every skill must declare which files it reads and writes. A skill that produces no file output is suspicious — it probably should.

### Principle 2: Contracts precede implementations

> **Define the interface before writing the code.**

Every skill, template, and platform module should have a spec (contract) before its implementation is written. The contract says what it reads, writes, and guarantees. The implementation fulfills the contract.

This principle exists because we built skills before their spec and had to rebuild them. The spec catches design errors cheaper than the implementation does.

**Implication**: New skills start as a contract in `skill-design-spec.md`, not as a SKILL.md file. New platform modules start as a dataclass in `rig/trial/schema.py`, not as runtime code.

### Principle 3: Outer loop and inner loop are separate concerns

> **Research reasoning and execution machinery must never be coupled.**

The outer loop (OBSERVE → ORIENT → HYPOTHESIZE → DESIGN → ANALYZE → REFLECT) decides *what to do and why*. The inner loop (HPO, trial, eval, promote) decides *how to do it*. They communicate through files (study.yaml, tracker.yaml, result.json, decision.yaml), never through shared state or function calls.

This principle exists because coupling them caused the original conductor to mix recommendation with execution. It also prevented inner-loop operations from being reused by batch HPO automation.

**Implication**: The conductor reads state and recommends. It never launches trials, runs evals, or promotes artifacts. Operations execute without needing research context — they read their own input contracts.

### Principle 4: The platform doesn't know what's inside the training loop

> **Training scripts are opaque. The platform manages everything around them.**

The rig platform handles: config → dispatch → track → collect → promote → cleanup. The training script (distillation, SFT, GRPO) handles: model loading, loss computation, optimization, checkpointing. The platform never parses training script internals.

This principle exists because distillation, SFT, and RL have fundamentally different training loops. Trying to abstract them into a generic "training step" would produce a lowest-common-denominator abstraction that helps nobody.

**Implication**: Method-specific behavior lives in MethodAdapters (task repo), not in rig core. The platform's TrialConfig.params is an opaque dict — the platform doesn't interpret its contents.

### Principle 5: Artifacts are typed, have identity, and declare their lifecycle

> **Every artifact has a type, a producer, and a promotion state.**

Artifacts are not just files on disk — they're typed objects with stable identity (artifact_id), declared producers (which Execution created them), consumers (which Executions used them), and lifecycle state (RAW → CANDIDATE → BENCHMARKED → DEPLOYABLE → DEPLOYED → ARCHIVED).

This principle exists because the H7 checkpoint was lost due to no artifact tracking. If it had been registered with a promotion state and R2 URI, the loss would have been prevented.

**Implication**: `/rig-trial collect` reads declared outputs from study.yaml, verifies them against actual artifacts, and registers them. It doesn't assume what artifact types a trial produces.

### Principle 6: Tracker is the durable study state, not the HPO engine

> **tracker.yaml survives session boundaries. Vizier and Optuna don't.**

Vizier is in-memory. Optuna is SQLite (survives sessions but isn't file-driven). tracker.yaml is the durable, portable, version-controlled record of what was planned, what's done, and what's next.

This principle exists because HPO studies can span multiple sessions, be interrupted by instance failures, and need to resume without re-running completed trials.

**Implication**: `/rig-hpo ask` writes to tracker.yaml before calling Vizier. `/rig-hpo tell` writes to tracker.yaml after calling Optuna. If Vizier crashes, tracker.yaml still knows what was tried.

### Principle 7: Never destroy compute before verifying artifacts

> **R2 upload confirmed → instance destroy. Never the reverse.**

This is the H7 rule. It exists because a Vast.ai instance was destroyed before its best checkpoint was uploaded to R2, permanently losing our best model.

**Implication**: `/rig-trial collect` has an invariant: declared output artifacts must be verified in R2 (or local persistent storage) before the backend instance is destroyed. If upload fails, the instance stays alive and the error is reported.

### Principle 8: W&B is a visualization layer, not a source of truth

> **W&B mirrors. Files rule.**

W&B is excellent for time-series metrics, config comparison, and dashboards. It is not reliable as the canonical source for trial results, artifact lineage, or promotion state. Those live in `runs/{id}/result.json`, `manifest.json`, and `registry.json`.

This principle exists because W&B runs can be edited, deleted, or inaccessible. File-based truth is version-controlled, portable, and readable by any agent.

**Implication**: The platform writes to W&B for visualization but reads from local files for decisions. `/rig-analyze` reads result.json, not W&B API.

---

## 5. Non-Negotiable Architectural Boundaries

These are the specific structural decisions that should not be reversed:

| Boundary | What it means | What violating it looks like |
|----------|-------------|----------------------------|
| **Conductor is read-only** | `/rig` only reads state and recommends. Never executes. | Conductor launching trials, running evals, or modifying files. |
| **Skills communicate via files** | Input = files on disk. Output = files on disk. | Skills that depend on information passed through chat context or function arguments. |
| **Platform core is method-agnostic** | `rig/` package has no SN97-specific or SN120-specific code. | Importing `eval_local.py` from rig core. KL-specific logic in `rig/trial/`. |
| **tracker.yaml supports dynamic HPO** | Trials can be appended during study execution. | Requiring all trials to be known at study design time. |
| **collect is artifact-declared** | What to collect is defined by study.yaml, not hardcoded. | Collect assuming every trial produces model.safetensors. |
| **Templates define schemas** | Stage artifact formats are defined by templates in `templates/`. | Skills inventing ad-hoc file formats not in templates. |
| **Monorepo with task subdirectories** | docs/, skills, templates at top level. sn97/, sn120/ are task dirs. | Moving docs into task dirs. Putting skills inside sn97/. |

---

## 6. Common Failure Modes

### Drift 1: State migrates back into chat

**How it happens**: An agent makes a research decision ("let's try TAD next") but only says it in chat. No file updated. Next session doesn't know about the decision.

**Prevention**: Principle 1. Every decision → decision.yaml or research-state.yaml. The `/rig-reflect` skill enforces this.

### Drift 2: Conductor becomes a god-skill

**How it happens**: Someone adds "and also launch the trial" to the conductor because it's convenient. Then "and also collect results." Soon the conductor is a 500-line monolith that does everything.

**Prevention**: Principle 3. The conductor recommends, operations execute. If the conductor is modifying files (other than reading state), it's violating its contract.

### Drift 3: Platform absorbs method-specific logic

**How it happens**: Adding "teacher_model" handling to `rig/trial/record.py` because SN97 distillation needs it. Then adding "lora_config" for SN120 SFT. Soon rig core is a grab-bag of method-specific logic.

**Prevention**: Principle 4. Method-specific logic lives in MethodAdapters in task directories. rig/trial/schema.py has `params: dict` which is opaque to the platform.

### Drift 4: HPO state lives only in Optuna

**How it happens**: Relying on Optuna SQLite for "which trials have been run" instead of tracker.yaml. Session crashes, Optuna DB is on a different machine, study state is lost.

**Prevention**: Principle 6. tracker.yaml is the durable record. Optuna is a convenience cache.

### Drift 5: Collect assumes training

**How it happens**: Adding eval-only or data-prep execution types, but `/rig-trial collect` still checks for model.safetensors. Eval trials fail collect because they don't produce checkpoints.

**Prevention**: Principle 5. Collect reads declared outputs from study.yaml. Different execution types declare different artifacts.

### Drift 6: Skills designed by implementation, not by contract

**How it happens**: Writing a SKILL.md by thinking "what should this skill do?" instead of "what contract does this skill fulfill?" The skill works for one case but doesn't compose with others.

**Prevention**: Principle 2. Contract first in skill-design-spec.md. SKILL.md implements the contract.

### Drift 7: docs/ fragments back into task dirs

**How it happens**: Someone puts a new spec in sn97/docs/ because it's "SN97-specific." Then another in sn120/docs/. Soon there are 3 docs directories and no one knows where to find things.

**Prevention**: All specs, designs, and architecture docs go in top-level `docs/`. Task-specific research data (findings.md, literature/) stays in task dirs. The distinction: "how to build the platform" → docs/. "What we learned from experiments" → sn97/.

---

## 7. Review Checklist for Future Changes

Before approving any new skill, contract, module, or architectural change, check:

### File discipline
- [ ] Does this change produce at least one file artifact?
- [ ] Can a new session reconstruct the change's effect by reading files alone?
- [ ] Is the file path defined in templates/ or documented in a spec?

### Boundary respect
- [ ] Does the conductor remain read-only?
- [ ] Does the platform core remain method-agnostic?
- [ ] Do inner-loop operations work without outer-loop context?
- [ ] Does the change avoid coupling HPO state to a specific engine (Vizier/Optuna)?

### Contract alignment
- [ ] Was the contract defined before the implementation?
- [ ] Does the implementation match the contract in skill-design-spec.md?
- [ ] If a new file format is introduced, is there a template in templates/?

### Artifact safety
- [ ] Does `/rig-trial collect` still verify declared artifacts before destroying instances?
- [ ] Are new artifact types registered in the type registry (`rig/artifact/types.py`)?
- [ ] Does the promotion state machine still apply?

### Method neutrality
- [ ] Would this change work for distillation AND SFT AND RL?
- [ ] If not, is the method-specific part isolated in a MethodAdapter or task directory?
- [ ] Does rig/ package import anything from sn97/ or sn120/? (It must not.)

### Composability
- [ ] Can this change be used by batch HPO automation?
- [ ] Can this change be invoked independently of the conductor?
- [ ] Does this change break the existing skill handoff chain?

---

## 8. Final Recommendation

Treat this document like a constitution — hard to amend, easy to reference. When in doubt about a design decision, check these principles before proceeding. If a proposed change violates a principle, either:
1. Don't do it, or
2. Amend the principle first (with explicit reasoning for why it no longer applies)

The principles here are not arbitrary preferences. Each one was learned through a concrete failure or a design iteration in this project. They encode hard-won knowledge that should not be re-learned.
