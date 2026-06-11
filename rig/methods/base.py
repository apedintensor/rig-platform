"""
MethodAdapter protocol — the interface each experiment family implements.

Each method family (distillation, SFT, RL/GRPO, eval-only, etc.) provides
an adapter that translates between the platform's generic trial contracts
and method-specific training scripts, search spaces, and eval configs.

The platform does NOT abstract the training loop — it abstracts everything
around it: config → dispatch → track → collect → promote.

See: docs/re-architecture-spec.md §15.4
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from rig.artifact.types import Artifact
from rig.backend.protocol import ResourceSpec
from rig.trial.schema import TrialConfig, TrialResult


@runtime_checkable
class MethodAdapter(Protocol):
    """Interface each experiment family must implement.

    Implementations live in task repos (not in rig core):
      discord-bitnews: distillation adapter
      120-project: sft adapter, grpo adapter
    """

    @property
    def family(self) -> str:
        """Experiment family: DISTILLATION | SFT | RL_GRPO | EVAL_ONLY | ..."""
        ...

    def build_train_command(self, config: TrialConfig) -> str:
        """Build the shell command to run training.

        The command is passed to Backend.launch() as an opaque string.
        The platform does not parse or modify it.

        Example returns:
          "torchrun --nproc_per_node=4 train_distill.py --lr 1e-5 --steps 3000"
          "accelerate launch --config_file fsdp2.yaml 05_sft_warmup.py --lr 1e-4"
        """
        ...

    def parse_result(self, raw_output: dict[str, Any]) -> TrialResult:
        """Parse backend output into standard TrialResult.

        Called after Backend.collect_files() with the collected result data.
        Responsible for:
          - Extracting the objective value
          - Classifying trial state (COMPLETE, FAILED, etc.)
          - Building artifact references
          - Extracting method-specific metrics
        """
        ...

    def get_search_space(self) -> dict[str, Any]:
        """Return HPO search space definition.

        Keys are parameter names, values are dicts with:
          type: "float" | "int" | "categorical"
          low: numeric lower bound (float/int)
          high: numeric upper bound (float/int)
          choices: list of options (categorical)
          log: bool (log-scale sampling)

        Example:
          {
            "lr": {"type": "float", "low": 1e-6, "high": 1e-3, "log": True},
            "scheduler": {"type": "categorical", "choices": ["cosine", "constant"]},
            "max_steps": {"type": "int", "low": 200, "high": 5000},
          }
        """
        ...

    def get_eval_config(self, checkpoint: Artifact) -> dict[str, Any]:
        """Build eval config for a training output.

        Returns a dict that can be used to construct an EVAL_ONLY TrialConfig.
        """
        ...

    def get_resource_requirements(self, config: TrialConfig) -> ResourceSpec:
        """Compute GPU/memory/disk requirements for a trial config.

        Used by the orchestrator to select backend and instance.
        """
        ...

    def get_wandb_extension(self) -> dict[str, Any]:
        """Return method-specific W&B config and summary field definitions.

        Used by the tracking layer to extend the base W&B schema.
        """
        ...
