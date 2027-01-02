"""Scenario and sensitivity analysis for provider returns."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from .returns import _clean_return_series, build_market_proxy, load_provider_return_series


def _scenario_labels(market_returns: pd.Series) -> pd.Series:
    labels = pd.Series(index=market_returns.index, dtype="object")
    labels[market_returns >= 0] = "bull"
    labels[market_returns < 0] = "bear"
    return labels


def _window_sensitivity(returns: pd.Series, windows: List[int]) -> Dict[str, float]:
    clean = pd.to_numeric(returns, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if not clean.index.is_monotonic_increasing:
        clean = clean.sort_index()
    out: Dict[str, float] = {}
    for window in windows:
        if isinstance(window, bool) or window <= 0:
            raise ValueError(f"Window size must be positive, got {window}.")
        if len(clean) < window:
            out[f"mean_return_{window}d"] = 0.0
            continue
        out[f"mean_return_{window}d"] = float(clean.tail(window).mean())
    return out


def build_scenario_sensitivity(data_dir: Path, output_path: Path) -> pd.DataFrame:
    provider_returns = load_provider_return_series(data_dir)
    market = _clean_return_series(build_market_proxy(provider_returns))
    labels = _scenario_labels(market)

    rows = []
    windows = [63, 126, 252]
    for provider, ret in provider_returns.items():
        clean_ret = _clean_return_series(ret).rename("returns")
        aligned = pd.concat([clean_ret, labels.rename("scenario")], axis=1, join="inner").dropna()
        bull_series = aligned.loc[aligned["scenario"] == "bull", "returns"]
        bear_series = aligned.loc[aligned["scenario"] == "bear", "returns"]
        bull_mean = float(bull_series.mean()) if not bull_series.empty else 0.0
        bear_mean = float(bear_series.mean()) if not bear_series.empty else 0.0
        sensitivity = _window_sensitivity(clean_ret, windows)
        rows.append(
            {
                "provider": provider,
                "bull_mean_return": round(bull_mean, 6),
                "bear_mean_return": round(bear_mean, 6),
                "regime_delta_bull_minus_bear": round(bull_mean - bear_mean, 6),
                **{k: round(v, 6) for k, v in sensitivity.items()},
            }
        )

    df = (
        pd.DataFrame(rows).sort_values("regime_delta_bull_minus_bear", ascending=False).reset_index(drop=True)
        if rows
        else pd.DataFrame(
            columns=[
                "provider",
                "bull_mean_return",
                "bear_mean_return",
                "regime_delta_bull_minus_bear",
                *(f"mean_return_{w}d" for w in windows),
            ]
        )
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    return df
