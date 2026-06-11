from setuptools import setup, find_packages

setup(
    name="rig",
    version="0.1.0",
    description="Research execution platform — experiment rig for distillation, SFT, RL across multi-backend GPU compute",
    author="Dan Mo",
    packages=find_packages(),
    python_requires=">=3.10",
    install_requires=[
        # No runtime deps in Phase A — contracts only.
        # Task repos bring their own torch/transformers/wandb.
    ],
)
