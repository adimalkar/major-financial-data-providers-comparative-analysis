"""Core metric functions for provider data-quality scoring."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from .._dates import normalize_timestamp


@dataclass(frozen=True)
class MetricResult:
    name: str
    score: float
    detail: str


def clamp_0_100(value: float) -> float:
    if value is None or pd.isna(value):
        return 0.0
    numeric = float(value)
    if not np.isfinite(numeric):
        return 0.0
    return float(max(0.0, min(100.0, numeric)))


def completeness_score(df: pd.DataFrame, required_columns: Iterable[str]) -> float:
    """Score based on non-null share of selected columns."""
    req_cols = list(dict.fromkeys(required_columns))
    if df.empty or not req_cols:
        return 0.0
    present_cols = [c for c in req_cols if c in df.columns]
    if not present_cols:
        return 0.0
    missing_cells = sum(
        int(df[c].isna().sum()) if isinstance(df[c], pd.Series) else int(df[c].iloc[:, 0].isna().sum())
        for c in present_cols
    )
    missing_cells += len(df) * (len(req_cols) - len(present_cols))
    total_cells = len(df) * len(req_cols)
    non_null_share = 1.0 - float(missing_cells) / float(total_cells)
    return clamp_0_100(non_null_share * 100.0)


def uniqueness_score(df: pd.DataFrame, key_columns: Iterable[str]) -> float:
    """Score based on duplicate ratio over provider's primary key."""
    cols = list(dict.fromkeys(key_columns))
    if df.empty or not cols or any(c not in df.columns for c in cols):
        return 0.0
    dup_ratio = float(df.duplicated(subset=cols).mean())
    return clamp_0_100((1.0 - dup_ratio) * 100.0)


def timeliness_score(provider_max_date: Optional[pd.Timestamp], global_max_date: Optional[pd.Timestamp]) -> float:
    """Proxy timeliness score from staleness in days vs freshest provider."""
    provider_dt = normalize_timestamp(provider_max_date)
    global_dt = normalize_timestamp(global_max_date)
    if provider_dt is None or global_dt is None:
        return 0.0
    lag_days = max(0, int((global_dt - provider_dt).days))
    # 0-day lag => 100, 365+ day lag => 0
    return clamp_0_100(100.0 * (1.0 - min(lag_days, 365) / 365.0))


def consistency_score(abs_percent_diff_series: pd.Series) -> float:
    """Score from relative price disagreement vs other sources."""
    clean = (
        pd.to_numeric(abs_percent_diff_series, errors="coerce")
        .replace([np.inf, -np.inf], np.nan)
        .dropna()
        .abs()
    )
    if clean.empty:
        return 0.0
    # 0% median diff => 100, 10% or worse => 0
    median_diff = float(clean.median())
    return clamp_0_100(100.0 * (1.0 - min(median_diff, 10.0) / 10.0))


def integrity_score(non_null_ratio: float) -> float:
    """Translate integrity ratio to score."""
    return clamp_0_100(non_null_ratio * 100.0)
