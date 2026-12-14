"""Stopcast: bus stop congestion estimation from public data.

Core API:
    estimate_wait   -- per-stop, per-hour waiting population W(s,t)
    grade_wait      -- congestion grade (여유/보통/혼잡) from W
    compute_thresholds -- percentile grade thresholds from a wait table
"""

from stopcast.dataset import load_dataset
from stopcast.estimator.congestion import compute_thresholds, grade_wait
from stopcast.estimator.wait_population import estimate_wait

__version__ = "0.3.1"
__all__ = ["estimate_wait", "grade_wait", "compute_thresholds", "load_dataset", "__version__"]
