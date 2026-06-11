"""
Spartan HPC backend — SLURM-based job submission.

Spartan is UniMelb's HPC cluster:
  - Submit via sbatch
  - Poll via squeue/sacct
  - Collect via filesystem (GPFS shared storage)
  - No destroy needed (shared cluster, job ends naturally)

Unlike Vast/RunPod, there's no instance creation or destruction.
Cost is effectively $0 (university allocation).

Phase C: runtime implementation.
Requires: SSH access to spartan.hpc.unimelb.edu.au
"""

from __future__ import annotations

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


# SLURM partition → GPU mapping
PARTITIONS: dict[str, dict[str, Any]] = {
    "gpu-a100": {"gpu_type": "A100_80GB", "max_gpus": 4, "max_hours": 48},
    "gpu-a100-short": {"gpu_type": "A100_80GB", "max_gpus": 4, "max_hours": 4},
    "gpgpu": {"gpu_type": "P100", "max_gpus": 4, "max_hours": 168},
}


class SpartanBackend:
    """Spartan HPC backend implementing the rig Backend protocol.

    Uses SSH to submit SLURM jobs to Spartan and poll their status.
    File transfer uses the shared GPFS filesystem.
    """

    def __init__(
        self,
        ssh_user: str = "",
        ssh_host: str = "spartan.hpc.unimelb.edu.au",
        work_dir: str = "/data/gpfs/projects/punim1993/dan/distil",
    ):
        self._ssh_user = ssh_user
        self._ssh_host = ssh_host
        self._work_dir = work_dir

    @property
    def name(self) -> str:
        return "spartan"

    def _ssh(self, command: str, timeout: int = 30) -> tuple[int, str]:
        """Run a command on Spartan via SSH."""
        ssh_cmd = [
            "ssh", "-o", "StrictHostKeyChecking=no",
            "-o", "ConnectTimeout=10",
            f"{self._ssh_user}@{self._ssh_host}",
            command,
        ]
        try:
            result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=timeout)
            return result.returncode, result.stdout + result.stderr
        except subprocess.TimeoutExpired:
            return -1, "timeout"
        except Exception as e:
            return -1, str(e)

    def search_instances(self, spec: ResourceSpec) -> list[InstanceOffer]:
        """Return available SLURM partitions as 'offers'."""
        offers = []
        for partition, info in PARTITIONS.items():
            if spec.num_gpus <= info["max_gpus"]:
                offers.append(InstanceOffer(
                    offer_id=partition,
                    backend="spartan",
                    gpu_type=info["gpu_type"],
                    num_gpus=spec.num_gpus,
                    vram_gb=80.0 if "a100" in partition else 16.0,
                    disk_gb=500.0,  # GPFS
                    dph=0.0,  # free (university allocation)
                    region="Melbourne",
                    metadata={"partition": partition, "max_hours": info["max_hours"]},
                ))
        return offers

    def launch(
        self,
        offer: InstanceOffer,
        spec: "LaunchSpec",
    ) -> InstanceHandle:
        """Submit a SLURM batch job.

        Generates a SLURM script from the command and submits via sbatch.
        spec.data_files not used (Spartan uses shared filesystem).
        spec.bootstrap not used (Spartan venv has all deps pre-installed).
        """
        from rig.backend.protocol import LaunchSpec
        command = spec.command
        env = spec.env
        partition = offer.offer_id
        max_hours = offer.metadata.get("max_hours", 4)
        num_gpus = offer.num_gpus
        job_name = f"rig-{int(time.time())}"

        # Build SLURM script
        env_lines = "\n".join(f"export {k}='{v}'" for k, v in env.items())
        slurm_script = f"""#!/bin/bash
#SBATCH --job-name={job_name}
#SBATCH --partition={partition}
#SBATCH --gres=gpu:{num_gpus}
#SBATCH --time={max_hours}:00:00
#SBATCH --output={self._work_dir}/logs/{job_name}.out
#SBATCH --error={self._work_dir}/logs/{job_name}.err

# Environment
source {self._work_dir}/venv/bin/activate
{env_lines}

# Run
cd {self._work_dir}
{command}

# Save exit code
echo $? > {self._work_dir}/logs/{job_name}.exit_code
"""

        # Upload script and submit
        script_path = f"{self._work_dir}/logs/{job_name}.sh"

        # Ensure logs dir exists
        self._ssh(f"mkdir -p {self._work_dir}/logs")

        # Write script via SSH
        escaped_script = slurm_script.replace("'", "'\\''")
        self._ssh(f"cat > {script_path} << 'SLURM_EOF'\n{slurm_script}\nSLURM_EOF")

        # Submit
        rc, output = self._ssh(f"sbatch {script_path}", timeout=15)
        job_id = ""
        if rc == 0 and "Submitted batch job" in output:
            job_id = output.strip().split()[-1]

        if not job_id:
            raise RuntimeError(f"sbatch failed: {output}")

        return InstanceHandle(
            backend="spartan",
            instance_id=job_id,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            resource_spec=ResourceSpec(gpu_type=offer.gpu_type, num_gpus=num_gpus),
            offer=offer,
            metadata={"job_name": job_name, "partition": partition},
        )

    def poll(self, handle: InstanceHandle) -> InstanceStatus:
        """Check SLURM job status via squeue/sacct."""
        job_id = handle.instance_id

        # First try squeue (running jobs)
        rc, output = self._ssh(f"squeue -j {job_id} -h -o '%T'", timeout=10)
        if rc == 0 and output.strip():
            slurm_state = output.strip()
            state_map = {
                "PENDING": InstanceState.PENDING,
                "RUNNING": InstanceState.RUNNING,
                "COMPLETING": InstanceState.RUNNING,
                "COMPLETED": InstanceState.COMPLETED,
                "FAILED": InstanceState.FAILED,
                "CANCELLED": InstanceState.DESTROYED,
                "TIMEOUT": InstanceState.FAILED,
                "NODE_FAIL": InstanceState.FAILED,
                "PREEMPTED": InstanceState.FAILED,
            }
            return InstanceStatus(
                state=state_map.get(slurm_state, InstanceState.RUNNING),
            )

        # Job not in squeue — check sacct (completed jobs)
        rc, output = self._ssh(
            f"sacct -j {job_id} -n -o State,ExitCode --parsable2",
            timeout=10,
        )
        if rc == 0 and output.strip():
            parts = output.strip().split("|")
            state_str = parts[0] if parts else ""
            exit_str = parts[1] if len(parts) > 1 else "0:0"
            exit_code = int(exit_str.split(":")[0]) if ":" in exit_str else 0

            if "COMPLETED" in state_str:
                return InstanceStatus(state=InstanceState.COMPLETED, exit_code=exit_code)
            elif "FAILED" in state_str or "TIMEOUT" in state_str:
                return InstanceStatus(state=InstanceState.FAILED, exit_code=exit_code)

        return InstanceStatus(state=InstanceState.PENDING)

    def collect_files(
        self,
        handle: InstanceHandle,
        paths: list[str],
    ) -> dict[str, bytes]:
        """Read files from GPFS via SSH cat."""
        collected = {}
        for path in paths:
            rc, output = self._ssh(f"cat {path}", timeout=30)
            if rc == 0:
                collected[path] = output.encode()
        return collected

    def destroy(self, handle: InstanceHandle) -> None:
        """Cancel SLURM job. Idempotent."""
        self._ssh(f"scancel {handle.instance_id}", timeout=10)

    def estimate_cost(
        self,
        spec: ResourceSpec,
        duration_hours: float,
    ) -> CostEstimate:
        """Spartan is free (university allocation)."""
        return CostEstimate(
            expected_usd=0.0,
            dph=0.0,
            estimated_hours=duration_hours,
            notes="University allocation (free)",
        )
