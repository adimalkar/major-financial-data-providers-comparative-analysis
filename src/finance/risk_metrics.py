"""Risk and performance metric calculations."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

from .returns import load_provider_return_series


TRADING_DAYS = 252


def _clean_returns(returns: pd.Series) -> pd.Series:
    return (
        pd.to_numeric(returns, errors="coerce")
        .replace([np.inf, -np.inf], np.nan)
        .dropna()
    )


def annualized_return(returns: pd.Series) -> float:
    clean = _clean_returns(returns)
    if clean.empty:
        return 0.0
    if (clean <= -1.0).any():
        return -1.0
    years = max(len(clean) / TRADING_DAYS, 1e-9)
    exponent = float(np.log1p(clean).sum()) / years
    if exponent >= 709.0:
        return float("inf")
    return float(np.expm1(exponent))


def annualized_volatility(returns: pd.Series) -> float:
    clean = _clean_returns(returns)
    if len(clean) < 2:
        return 0.0
    return float(clean.std(ddof=1) * np.sqrt(TRADING_DAYS))


def sharpe_ratio(returns: pd.Series, risk_free_annual: float = 0.02) -> float:
    clean = _clean_returns(returns)
    if len(clean) < 2 or not np.isfinite(risk_free_annual):
        return 0.0
    daily_rf = risk_free_annual / TRADING_DAYS
    excess = clean - daily_rf
    vol = float(excess.std(ddof=1))
    if not np.isfinite(vol) or abs(vol) < 1e-12:
        return 0.0
    return float((excess.mean() / vol) * np.sqrt(TRADING_DAYS))


def sortino_ratio(returns: pd.Series, risk_free_annual: float = 0.02) -> float:
    clean = _clean_returns(returns)
    if clean.empty or not np.isfinite(risk_free_annual):
        return 0.0
    daily_rf = risk_free_annual / TRADING_DAYS
    excess = clean - daily_rf
    downside = np.minimum(0.0, excess.to_numpy(dtype=float))
    downside_dev = float(np.sqrt(np.mean(downside ** 2)))
    if not np.isfinite(downside_dev) or downside_dev < 1e-12:
        return 0.0
    return float((excess.mean() / downside_dev) * np.sqrt(TRADING_DAYS))


def max_drawdown(returns: pd.Series) -> float:
    clean = _clean_returns(returns)
    if clean.empty:
        return 0.0
    if (clean <= -1.0).any():
        return -1.0
    log_wealth = np.log1p(clean).cumsum()
    log_peak = np.maximum(0.0, log_wealth.cummax())
    drawdown = np.expm1(log_wealth - log_peak)
    return float(max(-1.0, drawdown.min()))


def build_provider_risk_metrics(data_dir: Path, output_path: Path) -> pd.DataFrame:
    series_map: Dict[str, pd.Series] = load_provider_return_series(data_dir)
    rows = []
    for provider, returns in series_map.items():
        rows.append(
            {
                "provider": provider,
                "observations": int(returns.shape[0]),
                "annualized_return": round(annualized_return(returns), 6),
                "annualized_volatility": round(annualized_volatility(returns), 6),
                "sharpe_ratio": round(sharpe_ratio(returns), 6),
                "sortino_ratio": round(sortino_ratio(returns), 6),
                "max_drawdown": round(max_drawdown(returns), 6),
            }
        )
    df = pd.DataFrame(rows).sort_values("sharpe_ratio", ascending=False).reset_index(drop=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    return df
