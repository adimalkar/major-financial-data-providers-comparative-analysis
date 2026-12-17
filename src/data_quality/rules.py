"""Threshold loading and pass/fail rule evaluation."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import pandas as pd
import yaml


def load_quality_config(config_path: Path) -> Dict:
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if (
        not isinstance(config, dict)
        or not isinstance(config.get("weights"), dict)
        or not isinstance(config.get("thresholds"), dict)
    ):
        raise ValueError(f"Invalid quality config structure in {config_path}")
    return config


def evaluate_thresholds(scores: Dict[str, float], thresholds: Dict[str, float]) -> Dict[str, str]:
    evaluation = {}
    for metric, threshold in thresholds.items():
        raw_value = scores.get(metric, 0.0)
        value = 0.0 if raw_value is None or pd.isna(raw_value) else float(raw_value)
        evaluation[f"{metric}_status"] = "pass" if value >= float(threshold) else "fail"
    return evaluation
