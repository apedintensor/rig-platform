"""Auto-capture operational friction memos from INFRA_FAIL trial outcomes.

Called by /rig-trial collect ONLY after final failure classification,
after all retries are exhausted. Never during intermediate retry attempts.

Dedup key: friction_type + backend. One active memo per combination.
If a matching memo exists, increments occurrences and appends evidence.
"""

import glob
import os
from datetime import date

import yaml


MEMO_DIR = "sn97/memos"
# Types that qualify as operational friction (not research-quality failures).
# Includes all INFRA_FAIL taxonomy types + DISK_FULL (infra provisioning issue
# even though taxonomy classifies it as FAILED).
OPS_FRICTION_TYPES = {
    "INSTANCE_LAUNCH", "SSH_CONNECT", "UPLOAD_FAIL",
    "SETUP_FAIL", "GPU_UNAVAILABLE", "DISK_FULL", "TIMEOUT_SETUP",
}


def capture_ops_friction(
    friction_type: str,
    backend: str,
    trial_id: str = "",
    instance_id: str = "",
    evidence_text: str = "",
) -> str | None:
    """Auto-capture or update an ops-fix memo for infrastructure friction.

    Only call this for INFRA_FAIL types, after retries are exhausted.
    Returns the memo file path (created or updated), or None if skipped.
    """
    if friction_type not in OPS_FRICTION_TYPES:
        return None

    os.makedirs(MEMO_DIR, exist_ok=True)
    dedup_key = f"{friction_type}_{backend}".lower()
    today = date.today().isoformat()

    # Check for existing active memo with same dedup key
    existing = _find_existing_memo(dedup_key)

    if existing:
        return _update_memo(existing, trial_id, backend, instance_id, evidence_text, today)
    else:
        return _create_memo(friction_type, backend, dedup_key, trial_id, instance_id, evidence_text, today)


def _find_existing_memo(dedup_key: str) -> str | None:
    """Find an active (non-archived) memo matching this dedup key."""
    for path in glob.glob(os.path.join(MEMO_DIR, "*.md")):
        if "_archive" in path or "attachments" in path:
            continue
        try:
            with open(path, "r") as f:
                content = f.read()
            if "---" not in content:
                continue
            parts = content.split("---", 2)
            if len(parts) < 3:
                continue
            fm = yaml.safe_load(parts[1])
            if (fm and fm.get("captured_by") == "auto"
                    and fm.get("dedup_key") == dedup_key
                    and fm.get("status") != "archived"):
                return path
        except Exception:
            continue
    return None


def _update_memo(path: str, trial_id: str, backend: str, instance_id: str, evidence_text: str, today: str) -> str:
    """Increment occurrences and append evidence to existing memo."""
    with open(path, "r") as f:
        content = f.read()

    parts = content.split("---", 2)
    fm = yaml.safe_load(parts[1])
    fm["occurrences"] = fm.get("occurrences", 1) + 1
    fm["last_occurrence"] = today
    if fm["occurrences"] >= 3 and fm.get("priority") != "hot":
        fm["priority"] = "hot"

    body = parts[2]
    evidence_entry = f"\n- Trial: {trial_id}, backend: {backend}"
    if instance_id:
        evidence_entry += f", instance: {instance_id}"
    if evidence_text:
        evidence_entry += f" — {evidence_text}"
    evidence_entry += f" ({today})"
    body += evidence_entry

    with open(path, "w") as f:
        f.write(f"---\n{yaml.dump(fm, default_flow_style=False).strip()}\n---{body}")

    return path


def _create_memo(friction_type: str, backend: str, dedup_key: str, trial_id: str,
                  instance_id: str, evidence_text: str, today: str) -> str:
    """Create a new ops-fix memo."""
    slug = dedup_key.replace("_", "-").lower()
    filename = f"{today}-auto-{slug}.md"
    path = os.path.join(MEMO_DIR, filename)

    # Avoid collision
    counter = 2
    while os.path.exists(path):
        filename = f"{today}-auto-{slug}-{counter}.md"
        path = os.path.join(MEMO_DIR, filename)
        counter += 1

    evidence_line = f"- Trial: {trial_id}, backend: {backend}"
    if instance_id:
        evidence_line += f", instance: {instance_id}"
    if evidence_text:
        evidence_line += f" — {evidence_text}"
    evidence_line += f" ({today})"

    content = f"""---
captured: {today}
source: auto-trial-collect
status: captured
priority: worth-checking
related: ops-fix
last_triaged: null
captured_by: auto
friction_type: {friction_type}
backend: {backend}
dedup_key: {dedup_key}
occurrences: 1
last_occurrence: {today}
---
# [Auto][{backend.capitalize()}] {friction_type.replace('_', ' ').title()}

## Summary
Trial failed with {friction_type} on {backend} after retries exhausted.

## Evidence
{evidence_line}
"""

    with open(path, "w") as f:
        f.write(content)

    return path
