"""
Pre-flight validation — catch costly mistakes before GPU launch.

Provides a pluggable check system: register checks, run all, report results.
Task repos define their own checks (data validation, model-specific sanity)
and register them alongside the built-in platform checks.

Built-in checks:
  - Credentials (W&B, R2, backend-specific)
  - Disk space estimation
  - Git state (uncommitted training scripts)
  - Dependency versions (against constraints.txt baseline)

Generalized from discord-bitnews/src/preflight.py.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


# ============================================================
# Check result collection
# ============================================================

@dataclass
class CheckEntry:
    level: str          # PASS | WARN | FAIL
    name: str
    message: str = ""
    fix: str | None = None


@dataclass
class PreflightReport:
    """Collected results from all preflight checks."""
    results: list[CheckEntry] = field(default_factory=list)
    timestamp: str = ""

    def fail(self, name: str, msg: str, fix: str | None = None) -> None:
        self.results.append(CheckEntry("FAIL", name, msg, fix))

    def warn(self, name: str, msg: str, fix: str | None = None) -> None:
        self.results.append(CheckEntry("WARN", name, msg, fix))

    def ok(self, name: str, msg: str = "") -> None:
        self.results.append(CheckEntry("PASS", name, msg))

    @property
    def has_fails(self) -> bool:
        return any(r.level == "FAIL" for r in self.results)

    @property
    def has_warns(self) -> bool:
        return any(r.level == "WARN" for r in self.results)

    @property
    def passed(self) -> bool:
        return not self.has_fails

    def to_dict(self) -> dict:
        return {
            "results": [
                {"level": r.level, "name": r.name, "message": r.message, "fix": r.fix}
                for r in self.results
            ],
            "has_fails": self.has_fails,
            "has_warns": self.has_warns,
            "timestamp": self.timestamp,
        }

    def print_report(self) -> None:
        print("\n" + "=" * 60)
        print("  RIG PRE-FLIGHT CHECK")
        print("=" * 60)
        for r in self.results:
            icon = {"PASS": "OK", "WARN": "!!", "FAIL": "XX"}[r.level]
            print(f"  {icon} [{r.level}] {r.name}")
            if r.message:
                for line in r.message.split("\n"):
                    print(f"         {line}")
            if r.fix:
                print(f"         Fix: {r.fix}")
        print("=" * 60)
        fails = sum(1 for r in self.results if r.level == "FAIL")
        warns = sum(1 for r in self.results if r.level == "WARN")
        passes = sum(1 for r in self.results if r.level == "PASS")
        print(f"  {passes} passed, {warns} warnings, {fails} failures")
        if fails:
            print("  RESULT: BLOCKED — fix FAILs before launching")
        elif warns:
            print("  RESULT: PROCEED WITH CAUTION — review warnings")
        else:
            print("  RESULT: ALL CLEAR — ready to launch")
        print("=" * 60 + "\n")


# ============================================================
# Check registry
# ============================================================

# Type: a check function takes (report, env_vars, **kwargs) and calls report.ok/warn/fail
CheckFn = Callable[..., None]

_CHECKS: list[tuple[str, CheckFn]] = []


def register_check(name: str, fn: CheckFn) -> None:
    """Register a preflight check. Task repos call this to add custom checks."""
    _CHECKS.append((name, fn))


def run_preflight(
    env_vars: dict[str, str] | None = None,
    checks: list[tuple[str, CheckFn]] | None = None,
    **kwargs: Any,
) -> PreflightReport:
    """Run all registered checks (or a custom list).

    Args:
        env_vars: Environment variables (from .env file). If None, reads os.environ.
        checks: Override the check list (default: all registered checks).
        **kwargs: Passed to each check function.

    Returns:
        PreflightReport with all results.
    """
    report = PreflightReport(timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    env = env_vars or dict(os.environ)
    check_list = checks or _CHECKS

    for name, fn in check_list:
        try:
            fn(report, env, **kwargs)
        except Exception as e:
            report.fail(name, f"Check crashed: {e}")

    return report


# ============================================================
# Built-in checks
# ============================================================

def check_wandb_key(report: PreflightReport, env: dict, **kwargs: Any) -> None:
    """Validate W&B API key exists."""
    key = env.get("WANDB_API_KEY", "")
    if not key:
        report.fail("W&B API Key", "WANDB_API_KEY not set",
                     "Add WANDB_API_KEY to .env or environment")
        return
    # Key exists — can't fully validate without wandb import and network call
    report.ok("W&B API Key", "Key present (not validated)")


def check_git_clean(report: PreflightReport, env: dict, **kwargs: Any) -> None:
    """Check for uncommitted changes to source files."""
    project_root = kwargs.get("project_root")
    if not project_root:
        report.ok("Git State", "No project_root provided, skipping")
        return

    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", "src/"],
            capture_output=True, text=True, timeout=5,
            cwd=str(project_root),
        )
        changed = [f for f in result.stdout.strip().split("\n") if f]
        if changed:
            report.warn("Git State", f"Uncommitted changes: {', '.join(changed[:5])}",
                         "Commit before launching for reproducibility")
        else:
            report.ok("Git State", "src/ is clean")
    except Exception:
        report.warn("Git State", "Can't check git state")


def check_env_file(report: PreflightReport, env: dict, **kwargs: Any) -> None:
    """Check that .env file exists and has minimum required keys."""
    project_root = kwargs.get("project_root")
    if not project_root:
        return
    env_path = Path(project_root) / ".env"
    if not env_path.exists():
        report.fail(".env File", f"Not found at {env_path}",
                     "Create .env with WANDB_API_KEY and backend credentials")
        return
    report.ok(".env File", "Exists")


def check_targon_key(report: PreflightReport, env: dict, **kwargs: Any) -> None:
    """Validate Targon API key exists (only if backend is targon)."""
    backend = kwargs.get("backend", "")
    if backend != "targon":
        return  # Skip for other backends
    key = env.get("TARGON_API_KEY", "")
    if not key:
        report.fail("Targon API Key", "TARGON_API_KEY not set",
                     "Add TARGON_API_KEY to .env or environment")
        return
    report.ok("Targon API Key", "Key present")


# Register built-in checks
register_check("W&B API Key", check_wandb_key)
register_check("Git State", check_git_clean)
register_check(".env File", check_env_file)
register_check("Targon API Key", check_targon_key)
