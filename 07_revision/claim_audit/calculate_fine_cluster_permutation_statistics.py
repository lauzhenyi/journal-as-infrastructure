#!/usr/bin/env python3
"""Run the shared implementation of this analysis stage."""
from pathlib import Path
import runpy

# The shared implementation is stage 07_16 in this release. Run from the
# project root; stage 07_16 resolves its data paths from the working directory.
script = Path(__file__).resolve().parents[1] / "07_16_build_fine_cluster_permutations.py"
runpy.run_path(str(script), run_name="__main__")
