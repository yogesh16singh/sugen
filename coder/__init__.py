"""ICD-11 clinical coding engine."""

from __future__ import annotations

import os

# One thread per worker. Set before numpy is imported anywhere in the process.
for _var in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_var, "1")

__version__ = "0.2.0"
