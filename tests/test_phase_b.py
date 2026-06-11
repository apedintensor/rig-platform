"""
Phase B tests — trial runtime, preflight, postmortem, W&B middleware.

These tests validate the runtime modules without requiring W&B or GPU.
W&B-dependent code paths are tested via mock/absence handling.
"""

import json
import tempfile
from pathlib import Path

import pytest

from rig.trial.schema import TrialConfig, TrialResult, Execution, Event, FailureRecord


# ============================================================
# trial/record.py
# ============================================================

class TestRecord:
    def test_make_trial_id(self):
        from rig.trial.record import make_trial_id
        tid = make_trial_id("proxy_sweep_v1", 3)
        assert tid.startswith("proxy_sweep_v1__trial_003__")
        assert "T" in tid  # timestamp

    def test_make_run_id(self):
        from rig.trial.record import make_run_id
        rid = make_run_id("h8_80k_lr1e-5")
        assert rid.startswith("h8_80k_lr1e-5_")

    def test_init_run_dir_creates_structure(self, tmp_path):
        from rig.trial.record import init_run_dir, load_status
        runs_dir = tmp_path / "runs"
        run_dir = init_run_dir(runs_dir, "test_trial_001")

        assert run_dir.exists()
        assert (run_dir / "status.json").exists()

        status = load_status(run_dir)
        assert status["trial_id"] == "test_trial_001"
        assert status["status"] == "initialized"

    def test_init_run_dir_with_config(self, tmp_path):
        from rig.trial.record import init_run_dir, load_config
        runs_dir = tmp_path / "runs"
        config = TrialConfig(
            trial_id="test_001",
            study_name="test_study",
            experiment_family="DISTILLATION",
            params={"lr": 1e-5},
        )
        run_dir = init_run_dir(runs_dir, "test_001", config=config)

        loaded = load_config(run_dir)
        assert loaded["trial_id"] == "test_001"
        assert loaded["params"]["lr"] == 1e-5

    def test_write_and_load_result(self, tmp_path):
        from rig.trial.record import init_run_dir, write_result, load_result
        runs_dir = tmp_path / "runs"
        run_dir = init_run_dir(runs_dir, "test_001")

        result = TrialResult(
            trial_id="test_001",
            trial_state="COMPLETE",
            objective=0.1111,
            metrics={"best_eval_kl": 0.1111},
        )
        write_result(run_dir, result)

        loaded = load_result(run_dir)
        assert loaded["objective"] == 0.1111
        assert loaded["metrics"]["best_eval_kl"] == 0.1111

    def test_write_manifest_with_lineage(self, tmp_path):
        from rig.trial.record import init_run_dir, write_manifest, load_manifest
        runs_dir = tmp_path / "runs"
        run_dir = init_run_dir(runs_dir, "test_001")

        execution = Execution(
            execution_id="test_001",
            execution_type="TRAIN",
            inputs=[Event(execution_id="test_001", artifact_id="dataset/climbmix@v2",
                          event_type="INPUT", role="training_data")],
            outputs=[Event(execution_id="test_001", artifact_id="sn97/checkpoint/test@v1",
                           event_type="OUTPUT", role="best_checkpoint")],
        )
        write_manifest(run_dir, execution)

        loaded = load_manifest(run_dir)
        assert loaded["execution_id"] == "test_001"
        assert len(loaded["inputs"]) == 1
        assert loaded["inputs"][0]["role"] == "training_data"

    def test_update_status(self, tmp_path):
        from rig.trial.record import init_run_dir, update_status, load_status
        runs_dir = tmp_path / "runs"
        run_dir = init_run_dir(runs_dir, "test_001")

        update_status(run_dir, "running", extra={"backend": "vast"})
        status = load_status(run_dir)
        assert status["status"] == "running"
        assert status["backend"] == "vast"

    def test_list_runs(self, tmp_path):
        from rig.trial.record import init_run_dir, list_runs
        runs_dir = tmp_path / "runs"
        init_run_dir(runs_dir, "trial_001")
        init_run_dir(runs_dir, "trial_002")
        init_run_dir(runs_dir, "trial_003")

        runs = list_runs(runs_dir)
        assert len(runs) == 3

    def test_list_runs_empty(self, tmp_path):
        from rig.trial.record import list_runs
        runs = list_runs(tmp_path / "nonexistent")
        assert runs == []

    def test_idempotent_init(self, tmp_path):
        from rig.trial.record import init_run_dir, load_status
        runs_dir = tmp_path / "runs"
        run_dir1 = init_run_dir(runs_dir, "test_001")
        run_dir2 = init_run_dir(runs_dir, "test_001")
        assert run_dir1 == run_dir2
        # Status should not be overwritten
        status = load_status(run_dir1)
        assert status["status"] == "initialized"


# ============================================================
# trial/preflight.py
# ============================================================

class TestPreflight:
    def test_report_basics(self):
        from rig.trial.preflight import PreflightReport
        report = PreflightReport()
        report.ok("Test", "looks good")
        report.warn("Test2", "maybe issue")
        report.fail("Test3", "broken")

        assert len(report.results) == 3
        assert report.has_fails
        assert report.has_warns
        assert not report.passed

    def test_report_all_pass(self):
        from rig.trial.preflight import PreflightReport
        report = PreflightReport()
        report.ok("A")
        report.ok("B")
        assert report.passed
        assert not report.has_fails
        assert not report.has_warns

    def test_report_to_dict(self):
        from rig.trial.preflight import PreflightReport
        report = PreflightReport(timestamp="2026-04-10T00:00:00Z")
        report.ok("A", "good")
        report.fail("B", "bad", "fix it")

        d = report.to_dict()
        assert len(d["results"]) == 2
        assert d["has_fails"] is True
        assert d["timestamp"] == "2026-04-10T00:00:00Z"

    def test_run_preflight_with_checks(self):
        from rig.trial.preflight import run_preflight, PreflightReport

        def always_pass(report, env, **kw):
            report.ok("Always Pass")

        def always_fail(report, env, **kw):
            report.fail("Always Fail", "intentional")

        report = run_preflight(
            env_vars={"WANDB_API_KEY": "test"},
            checks=[("Pass", always_pass), ("Fail", always_fail)],
        )
        assert report.has_fails
        assert len(report.results) == 2

    def test_check_wandb_key_present(self):
        from rig.trial.preflight import PreflightReport, check_wandb_key
        report = PreflightReport()
        check_wandb_key(report, {"WANDB_API_KEY": "abc123"})
        assert report.results[0].level == "PASS"

    def test_check_wandb_key_missing(self):
        from rig.trial.preflight import PreflightReport, check_wandb_key
        report = PreflightReport()
        check_wandb_key(report, {})
        assert report.results[0].level == "FAIL"

    def test_crashed_check_doesnt_abort(self):
        from rig.trial.preflight import run_preflight

        def crasher(report, env, **kw):
            raise RuntimeError("boom")

        report = run_preflight(
            env_vars={},
            checks=[("Crasher", crasher)],
        )
        assert report.has_fails
        assert "crashed" in report.results[0].message.lower()


# ============================================================
# trial/postmortem.py
# ============================================================

class TestPostmortem:
    def test_collect_log_tail_from_file(self, tmp_path):
        from rig.trial.postmortem import collect_log_tail
        log_file = tmp_path / "training.log"
        log_file.write_text("\n".join([f"line {i}" for i in range(200)]))

        lines = collect_log_tail(log_file, n_lines=10)
        assert len(lines) == 10
        assert lines[-1] == "line 199"

    def test_collect_log_tail_missing_file(self):
        from rig.trial.postmortem import collect_log_tail
        lines = collect_log_tail("/nonexistent/path.log")
        assert lines == []

    def test_detect_failure_success(self):
        from rig.trial.postmortem import detect_failure_reason
        assert detect_failure_reason(0, []) == "success"

    def test_detect_failure_oom(self):
        from rig.trial.postmortem import detect_failure_reason
        reason = detect_failure_reason(1, ["Training step 100", "CUDA out of memory"])
        assert reason == "OOM"

    def test_detect_failure_nccl(self):
        from rig.trial.postmortem import detect_failure_reason
        reason = detect_failure_reason(1, ["NCCL error"])
        assert reason == "NCCL_TIMEOUT"

    def test_detect_failure_unknown(self):
        from rig.trial.postmortem import detect_failure_reason
        reason = detect_failure_reason(1, ["some random error"])
        assert reason == "UNKNOWN_CRASH"

    def test_estimate_cost_actual(self):
        from rig.trial.postmortem import estimate_cost
        cost = estimate_cost(wall_time_hours=2.5, dph=4.0)
        assert cost["estimated_cost_usd"] == 10.0
        assert cost["source"] == "actual_runtime"

    def test_estimate_cost_upper_bound(self):
        from rig.trial.postmortem import estimate_cost
        cost = estimate_cost(max_hours=3.0, dph=4.0)
        assert cost["estimated_cost_usd"] == 12.0
        assert cost["source"] == "max_hours_upper_bound"

    def test_estimate_cost_unknown(self):
        from rig.trial.postmortem import estimate_cost
        cost = estimate_cost()
        assert cost["estimated_cost_usd"] is None
        assert cost["source"] == "unknown"

    def test_build_postmortem(self):
        from rig.trial.postmortem import build_postmortem
        pm = build_postmortem(
            trial_id="test_001",
            exit_code=0,
            log_lines=["step 1", "step 2", "done"],
            cost={"dph": 4.0, "hours": 1.5, "estimated_cost_usd": 6.0},
        )
        assert pm["_schema"] == "Postmortem"
        assert pm["trial_id"] == "test_001"
        assert pm["failure_reason"] == "success"
        assert pm["cost"]["estimated_cost_usd"] == 6.0
        assert len(pm["log_tail"]) == 3

    def test_build_postmortem_with_failure(self):
        from rig.trial.postmortem import build_postmortem
        pm = build_postmortem(
            trial_id="test_002",
            exit_code=1,
            log_lines=["training", "CUDA out of memory"],
        )
        assert pm["failure_reason"] == "OOM"


# ============================================================
# tracking/wandb_middleware.py
# ============================================================

class TestWandbMiddleware:
    def test_build_wandb_config(self):
        from rig.tracking.wandb_middleware import build_wandb_config
        config = TrialConfig(
            trial_id="test_001",
            trial_number=1,
            study_name="test_study",
            experiment_family="DISTILLATION",
            backend="vast",
            gpu_config="4xH100_80GB",
            project="sn97",
            git_commit="abc123",
            params={"lr": 1e-5, "scheduler": "cosine"},
        )
        wc = build_wandb_config(config)

        assert wc["trial"]["id"] == "test_001"
        assert wc["trial"]["study"] == "test_study"
        assert wc["method"]["family"] == "DISTILLATION"
        assert wc["backend"]["name"] == "vast"
        assert wc["params"]["lr"] == 1e-5
        assert wc["provenance"]["project"] == "sn97"

    def test_build_wandb_tags(self):
        from rig.tracking.wandb_middleware import build_wandb_tags
        config = TrialConfig(
            experiment_family="SFT",
            backend="modal",
            study_name="sft_v4",
        )
        tags = build_wandb_tags(config)
        assert "SFT" in tags
        assert "modal" in tags
        assert "sft_v4" in tags

    def test_init_run_no_wandb(self):
        """init_run should return None when wandb not configured."""
        from rig.tracking.wandb_middleware import init_run
        import os
        # Ensure no W&B key
        old_key = os.environ.pop("WANDB_API_KEY", None)
        try:
            result = init_run(TrialConfig(trial_id="test"))
            # Either None (no key) or None (wandb not importable in test env)
            # Both are acceptable
        finally:
            if old_key:
                os.environ["WANDB_API_KEY"] = old_key

    def test_log_metrics_no_crash_without_wandb(self):
        """log_metrics should be safe to call without wandb initialized."""
        from rig.tracking.wandb_middleware import log_metrics
        log_metrics({"train/loss": 0.5})  # Should not raise

    def test_finish_run_no_crash_without_wandb(self):
        """finish_run should be safe to call without wandb initialized."""
        from rig.tracking.wandb_middleware import finish_run
        finish_run()  # Should not raise

    def test_set_summary_no_crash_without_wandb(self):
        """set_summary should be safe to call without wandb initialized."""
        from rig.tracking.wandb_middleware import set_summary
        result = TrialResult(trial_id="test", trial_state="COMPLETE", objective=0.1)
        set_summary(result)  # Should not raise


# ============================================================
# Integration: record + postmortem
# ============================================================

class TestRecordPostmortemIntegration:
    def test_full_trial_lifecycle(self, tmp_path):
        """Test the full trial lifecycle: init → config → status → result → postmortem."""
        from rig.trial.record import (
            init_run_dir, write_config, write_result,
            update_status, write_postmortem, load_config,
            load_result, load_status,
        )
        from rig.trial.postmortem import build_postmortem

        runs_dir = tmp_path / "runs"

        # 1. Init
        config = TrialConfig(
            trial_id="lifecycle_test",
            study_name="test",
            experiment_family="DISTILLATION",
            params={"lr": 1e-5},
        )
        run_dir = init_run_dir(runs_dir, "lifecycle_test", config=config)

        # 2. Start running
        update_status(run_dir, "running")

        # 3. Complete
        result = TrialResult(
            trial_id="lifecycle_test",
            trial_state="COMPLETE",
            objective=0.1111,
            wall_time_hours=1.5,
            cost_usd=6.0,
            metrics={"best_eval_kl": 0.1111},
        )
        write_result(run_dir, result)
        update_status(run_dir, "completed")

        # 4. Postmortem
        pm = build_postmortem(
            trial_id="lifecycle_test",
            exit_code=0,
            cost={"dph": 4.0, "hours": 1.5, "estimated_cost_usd": 6.0},
        )
        write_postmortem(run_dir, pm)

        # Verify everything is on disk
        assert load_config(run_dir)["trial_id"] == "lifecycle_test"
        assert load_result(run_dir)["objective"] == 0.1111
        assert load_status(run_dir)["status"] == "completed"
        assert (run_dir / "postmortem.json").exists()
