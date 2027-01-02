"""Threshold loading and pass/fail rule evaluation."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict

import pandas as pd
import yaml


def _validate_threshold(metric: str, raw_threshold: object) -> float:
    if isinstance(raw_threshold, bool):
        raise ValueError(f"Threshold for {metric!r} must be numeric, not bool.")
    try:
        threshold = float(raw_threshold)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Threshold for {metric!r} must be numeric.") from exc
    if not math.isfinite(threshold):
        raise ValueError(f"Threshold for {metric!r} must be finite.")
    return threshold


def load_quality_config(config_path: Path) -> Dict:
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if (
        not isinstance(config, dict)
        or not isinstance(config.get("weights"), dict)
        or not isinstance(config.get("thresholds"), dict)
    ):
        raise ValueError(f"Invalid quality config structure in {config_path}")
    for metric, raw_threshold in config["thresholds"].items():
        _validate_threshold(str(metric), raw_threshold)
    return config


def evaluate_thresholds(scores: Dict[str, float], thresholds: Dict[str, float]) -> Dict[str, str]:
    evaluation = {}
    for metric, raw_threshold in thresholds.items():
        threshold = _validate_threshold(str(metric), raw_threshold)
        raw_value = scores.get(metric, 0.0)
        if raw_value is None or isinstance(raw_value, bool) or pd.isna(raw_value):
            value = 0.0
        else:
            numeric = float(raw_value)
            value = numeric if math.isfinite(numeric) else 0.0
        evaluation[f"{metric}_status"] = "pass" if value >= threshold else "fail"
    return evaluation
