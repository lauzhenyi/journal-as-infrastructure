#!/usr/bin/env python3
"""Run the shared implementation of this analysis stage."""
from pathlib import Path
import runpy

root = next(parent for parent in Path(__file__).resolve().parents
            if (parent / "scripts/build_pair_level_boundary_audit.py").is_file())
runpy.run_path(str(root / "scripts/build_pair_level_boundary_audit.py"), run_name="__main__")
