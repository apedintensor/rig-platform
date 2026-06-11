"""
Vast.ai backend — consolidated implementation of the Backend protocol.

Consolidates the 3-file pattern from discord-bitnews:
  vast_lifecycle.py (CLI wrapper) + vast_trial_runner.py (trial lifecycle)
  + backends/vast_backend.py (thin adapter)
into a single Backend implementation.

Instance lifecycle:
  search (vastai search offers) → create (vastai create instance)
  → verify SSH → upload files (scp) → launch command (ssh)
  → poll status (ssh) → collect files (scp) → destroy (vastai destroy)

Reliability lessons (from docs/vast-reliability-final-report.md):
  - 60% of instances fail within first hour → retry is mandatory
  - SSH drops are #1 failure → aggressive health checks (30s)
  - Preemption is common → frequent checkpointing
  - Host quality varies → maintain blocklist

This module requires: subprocess, vastai CLI installed.
Phase C: runtime implementation (not just contracts).
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any

from rig.backend.protocol import (
    Backend,
    CostEstimate,
    InstanceHandle,
    InstanceOffer,
    InstanceState,
    InstanceStatus,
    ResourceSpec,
)


# ============================================================
# GPU config parsing
# ============================================================

# Map shorthand → vastai search filters
GPU_CONFIGS: dict[str, dict[str, Any]] = {
    "1xPRO6000S": {"gpu_name": "RTX PRO 6000 S", "num_gpus": 1},
    "1xA6000": {"gpu_name": "RTX A6000", "num_gpus": 1},
    "1xL40S": {"gpu_name": "L40S", "num_gpus": 1},
    "2xA100_80GB": {"gpu_name": "A100_SXM4", "num_gpus": 2},
    "4xH100_80GB": {"gpu_name": "H100_SXM5", "num_gpus": 4},
    "4xA100_80GB": {"gpu_name": "A100_SXM4", "num_gpus": 4},
}


def _parse_gpu_config(config_str: str) -> tuple[str, int]:
    """Parse '4xH100_80GB' → ('H100', 4)."""
    if config_str in GPU_CONFIGS:
        cfg = GPU_CONFIGS[config_str]
        return cfg["gpu_name"], cfg["num_gpus"]
    # Parse NxNAME format
    parts = config_str.split("x", 1)
    if len(parts) == 2 and parts[0].isdigit():
        return parts[1], int(parts[0])
    return config_str, 1


# ============================================================
# vastai CLI wrapper (private)
# ============================================================

def _vastai_cmd(args: list[str], timeout: int = 30) -> tuple[int, str, str]:
    """Run a vastai CLI command. Returns (returncode, stdout, stderr)."""
    cmd = ["vastai"] + args
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except FileNotFoundError:
        return -1, "", "vastai CLI not installed"


def _ssh_cmd(host: str, port: int, command: str, timeout: int = 30) -> tuple[int, str]:
    """Run command via SSH. Returns (returncode, output)."""
    ssh = [
        "ssh", "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=10",
        "-p", str(port), f"root@{host}",
        command,
    ]
    try:
        result = subprocess.run(ssh, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        return -1, "timeout"
    except Exception as e:
        return -1, str(e)


def _ssh_cmd_structured(host: str, port: int, command: str, timeout: int = 30) -> tuple[int, str, str]:
    """Run command via SSH. Returns (returncode, stdout, stderr) separately.
    Use this instead of _ssh_cmd when parsing stdout as structured data
    (JSON, file sizes, etc.) — avoids Vast SSH banner contamination from stderr."""
    ssh = [
        "ssh", "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=10",
        "-p", str(port), f"root@{host}",
        command,
    ]
    try:
        result = subprocess.run(ssh, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception as e:
        return -1, "", str(e)


def _scp_to(host: str, port: int, local_path: str, remote_path: str) -> bool:
    """Upload a file via SCP. Returns True on success."""
    cmd = [
        "scp", "-o", "StrictHostKeyChecking=no",
        "-P", str(port),
        local_path, f"root@{host}:{remote_path}",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return result.returncode == 0
    except Exception:
        return False


def _scp_from(host: str, port: int, remote_path: str, local_path: str) -> bool:
    """Download a file via SCP. Returns True on success."""
    cmd = [
        "scp", "-o", "StrictHostKeyChecking=no",
        "-P", str(port),
        f"root@{host}:{remote_path}", local_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return result.returncode == 0
    except Exception:
        return False


# ============================================================
# VastBackend — Backend protocol implementation
# ============================================================

class VastBackend:
    """Vast.ai backend implementing the rig Backend protocol.

    Uses the vastai CLI for instance management and SSH/SCP for
    file transfer and command execution.
    """

    @property
    def name(self) -> str:
        return "vast"

    def search_instances(self, spec: ResourceSpec) -> list[InstanceOffer]:
        """Search for available Vast.ai instances matching requirements."""
        gpu_name, num_gpus = _parse_gpu_config(spec.gpu_type)

        query = f"num_gpus={num_gpus} gpu_name={gpu_name} inet_down>200 disk_space>={spec.disk_gb}"
        if spec.min_vram_gb > 0:
            query += f" gpu_ram>={int(spec.min_vram_gb * 1024)}"  # Vast API uses MB
        if spec.max_dph > 0:
            query += f" dph<={spec.max_dph}"

        rc, stdout, stderr = _vastai_cmd(
            ["search", "offers", query, "--raw"],
            timeout=30,
        )
        if rc != 0:
            return []

        try:
            raw_offers = json.loads(stdout)
        except (json.JSONDecodeError, TypeError):
            return []

        offers = []
        for raw in raw_offers[:10]:  # top 10 by price
            offers.append(InstanceOffer(
                offer_id=str(raw.get("id", "")),
                backend="vast",
                gpu_type=raw.get("gpu_name", ""),
                num_gpus=raw.get("num_gpus", 1),
                vram_gb=raw.get("gpu_ram", 0) / 1024 if raw.get("gpu_ram") else 0,
                disk_gb=raw.get("disk_space", 0),
                dph=raw.get("dph_total", 0),
                region=raw.get("geolocation", ""),
                reliability_score=raw.get("reliability2", None),
                metadata={
                    "machine_id": raw.get("machine_id"),
                    "cuda_max_good": raw.get("cuda_max_good"),
                    "inet_down": raw.get("inet_down"),
                    "inet_up": raw.get("inet_up"),
                },
            ))

        return sorted(offers, key=lambda o: o.dph)

    def launch(
        self,
        offer: InstanceOffer,
        spec: "LaunchSpec",
    ) -> InstanceHandle:
        """Create a Vast.ai instance and start the command.

        This method:
          1. Creates the instance from the offer
          2. Waits for SSH to become available
          3. Uploads files via SCP (small launch artifacts)
          4. Stages bulk data files via SCP (if any)
          5. Wraps command in bootstrap script (if bootstrap="training")
          6. Sets environment variables and launches in background
        """
        from rig.backend.protocol import LaunchSpec
        command = spec.command
        env = spec.env
        files = spec.files or {}
        data_files = spec.data_files or {}
        docker_image = offer.metadata.get("docker_image") or "pytorch/pytorch:2.10.0-cuda12.8-cudnn9-devel"

        rc, stdout, stderr = _vastai_cmd([
            "create", "instance", offer.offer_id,
            "--image", docker_image,
            "--disk", str(int(offer.disk_gb)),
            "--raw",
        ], timeout=60)

        if rc != 0:
            raise RuntimeError(f"Failed to create instance: {stderr}")

        try:
            result = json.loads(stdout)
            instance_id = str(result.get("new_contract", result.get("id", "")))
        except (json.JSONDecodeError, TypeError):
            # Try to extract ID from text output
            instance_id = stdout.strip().split()[-1] if stdout.strip() else ""

        if not instance_id:
            raise RuntimeError(f"Could not parse instance ID from: {stdout}")

        # Wait for SSH
        host, port = self._wait_for_ssh(instance_id, timeout_sec=300)

        # Upload files
        if files:
            for remote_path, content in files.items():
                import tempfile
                with tempfile.NamedTemporaryFile(delete=False, suffix=".tmp") as f:
                    f.write(content if isinstance(content, bytes) else content.encode())
                    tmp_path = f.name
                try:
                    # Ensure remote directory exists
                    remote_dir = "/".join(remote_path.split("/")[:-1])
                    if remote_dir:
                        _ssh_cmd(host, port, f"mkdir -p {remote_dir}")
                    _scp_to(host, port, tmp_path, remote_path)
                finally:
                    os.unlink(tmp_path)

        # Stage bulk data files via SCP (separate from small script uploads)
        if data_files:
            for remote_path, local_path in data_files.items():
                local_size = os.path.getsize(local_path)
                local_mb = local_size // (1024 * 1024)
                print(f"Staging data: {local_path} -> {remote_path} ({local_mb} MB)")
                _ssh_cmd(host, port, f"mkdir -p {'/'.join(remote_path.split('/')[:-1])}")
                _scp_to(host, port, local_path, remote_path)

                # Verify remote file size matches local
                rc, size_out = _ssh_cmd(host, port, f"stat -c%s {remote_path}", timeout=10)
                remote_lines = size_out.strip().split('\n')
                try:
                    remote_size = int(remote_lines[-1].strip())
                except (ValueError, IndexError):
                    remote_size = 0
                if remote_size != local_size:
                    raise RuntimeError(
                        f"Data staging failed: {remote_path} size mismatch. "
                        f"Local={local_size} bytes, remote={remote_size} bytes"
                    )

        # Determine launch command (bootstrap wrapping if needed)
        if spec.bootstrap == "training":
            # Wrap in on-instance bootstrap script (handles deps, env verify, then runs command)
            launch_cmd = f"bash /data/src/vast_launch.sh {command}"
        else:
            launch_cmd = command

        # Set environment variables and launch in background
        env_exports = " && ".join(f"export {k}='{v}'" for k, v in env.items())
        full_cmd = f"{env_exports} && cd /data && nohup {launch_cmd} > /data/training.log 2>&1 &"
        _ssh_cmd(host, port, full_cmd, timeout=30)

        return InstanceHandle(
            backend="vast",
            instance_id=instance_id,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            resource_spec=ResourceSpec(
                gpu_type=offer.gpu_type,
                num_gpus=offer.num_gpus,
                disk_gb=offer.disk_gb,
                max_dph=offer.dph,
            ),
            offer=offer,
            metadata={"host": host, "port": port},
        )

    def poll(self, handle: InstanceHandle) -> InstanceStatus:
        """Check instance status via vastai + SSH."""
        # Check if instance still exists
        rc, stdout, stderr = _vastai_cmd(
            ["show", "instance", handle.instance_id, "--raw"],
            timeout=15,
        )

        if rc != 0:
            return InstanceStatus(state=InstanceState.DESTROYED)

        try:
            info = json.loads(stdout)
            if isinstance(info, list):
                info = info[0] if info else {}
        except (json.JSONDecodeError, TypeError):
            return InstanceStatus(state=InstanceState.FAILED)

        status = info.get("actual_status", info.get("status_msg", ""))

        if "running" in status.lower():
            # Check if training process is still running
            host = handle.metadata.get("host", "")
            port = handle.metadata.get("port", 22)
            if host:
                rc, output = _ssh_cmd(host, port, "pgrep -f 'torchrun\\|python.*train' || echo DONE", timeout=10)
                if "DONE" in output:
                    # Training finished — check exit code
                    rc2, exit_output = _ssh_cmd(host, port, "cat /data/.exit_code 2>/dev/null || echo -1", timeout=10)
                    try:
                        exit_code = int(exit_output.strip())
                    except ValueError:
                        exit_code = -1

                    # Get log tail
                    rc3, log_output = _ssh_cmd(host, port, "tail -5 /data/training.log 2>/dev/null", timeout=10)
                    log_tail = [l for l in log_output.strip().split("\n") if l]

                    state = InstanceState.COMPLETED if exit_code == 0 else InstanceState.FAILED
                    return InstanceStatus(
                        state=state,
                        exit_code=exit_code,
                        log_tail=log_tail,
                    )

            return InstanceStatus(state=InstanceState.RUNNING)
        elif "exited" in status.lower():
            return InstanceStatus(state=InstanceState.COMPLETED)
        else:
            return InstanceStatus(state=InstanceState.PENDING)

    def collect_files(
        self,
        handle: InstanceHandle,
        paths: list[str],
    ) -> dict[str, bytes]:
        """Download files from instance via SCP."""
        host = handle.metadata.get("host", "")
        port = handle.metadata.get("port", 22)
        if not host:
            return {}

        collected = {}
        for remote_path in paths:
            import tempfile
            with tempfile.NamedTemporaryFile(delete=False, suffix=".tmp") as f:
                tmp_path = f.name
            try:
                if _scp_from(host, port, remote_path, tmp_path):
                    with open(tmp_path, "rb") as f:
                        collected[remote_path] = f.read()
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)

        return collected

    def destroy(self, handle: InstanceHandle) -> None:
        """Destroy the Vast.ai instance. Idempotent."""
        _vastai_cmd(["destroy", "instance", handle.instance_id], timeout=30)

    def estimate_cost(
        self,
        spec: ResourceSpec,
        duration_hours: float,
    ) -> CostEstimate:
        """Estimate cost based on offers and expected duration."""
        offers = self.search_instances(spec)
        if not offers:
            return CostEstimate(notes="No offers found")

        cheapest = offers[0]
        return CostEstimate(
            min_usd=cheapest.dph * duration_hours,
            max_usd=cheapest.dph * duration_hours * 1.2,  # 20% buffer
            expected_usd=cheapest.dph * duration_hours,
            dph=cheapest.dph,
            estimated_hours=duration_hours,
        )

    # ---- Private helpers ----

    def _wait_for_ssh(self, instance_id: str, timeout_sec: int = 300) -> tuple[str, int]:
        """Wait for instance SSH to become available.

        Returns (host, port) tuple.
        Raises RuntimeError on timeout.
        """
        start = time.time()
        while time.time() - start < timeout_sec:
            rc, stdout, _ = _vastai_cmd(
                ["show", "instance", instance_id, "--raw"],
                timeout=15,
            )
            if rc == 0:
                try:
                    info = json.loads(stdout)
                    if isinstance(info, list):
                        info = info[0] if info else {}
                    host = info.get("ssh_host", "")
                    raw_port = info.get("ssh_port", 22)
                    try:
                        port = int(raw_port)
                    except (ValueError, TypeError):
                        # Vast API sometimes returns non-numeric port during startup
                        continue
                    if host and port:
                        # Try SSH connection
                        test_rc, _ = _ssh_cmd(host, port, "echo OK", timeout=10)
                        if test_rc == 0:
                            return host, port
                except (json.JSONDecodeError, TypeError):
                    pass
            time.sleep(15)

        raise RuntimeError(f"SSH timeout after {timeout_sec}s for instance {instance_id}")
