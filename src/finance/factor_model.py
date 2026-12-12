"""CAPM-style factor exposure summary for provider returns."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

from .returns import _clean_return_series, build_market_proxy, load_provider_return_series


TRADING_DAYS = 252


def _ols_alpha_beta(y: pd.Series, x: pd.Series) -> Dict[str, float]:
    y_clean = _clean_return_series(y).rename("y")
    x_clean = _clean_return_series(x).rename("x")
    aligned = pd.concat([y_clean, x_clean], axis=1, join="inner").dropna()
    if aligned.empty or aligned.shape[0] < 5:
        return {"alpha_annual": 0.0, "beta": 0.0, "r_squared": 0.0}

    y_vals = aligned.iloc[:, 0].to_numpy(dtype=float)
    x_vals = aligned.iloc[:, 1].to_numpy(dtype=float)
    x_mean = float(x_vals.mean())
    y_mean = float(y_vals.mean())
    var_x = float(np.mean((x_vals - x_mean) ** 2))
    if not np.isfinite(var_x) or var_x <= 1e-18:
        beta = 0.0
        alpha_daily = y_mean
        r_squared = 0.0
    else:
        cov = float(np.mean((x_vals - x_mean) * (y_vals - y_mean)))
        beta = cov / var_x
        alpha_daily = y_mean - beta * x_mean
        y_hat = alpha_daily + beta * x_vals
        ss_res = float(np.sum((y_vals - y_hat) ** 2))
        ss_tot = float(np.sum((y_vals - y_mean) ** 2))
        if not np.isfinite(ss_tot) or ss_tot <= 1e-18:
            r_squared = 0.0
        else:
            r_squared = float(min(1.0, max(0.0, 1.0 - ss_res / ss_tot)))

    if alpha_daily <= -1.0:
        alpha_annual = -1.0
    else:
        log_alpha = TRADING_DAYS * float(np.log1p(alpha_daily))
        alpha_annual = float("inf") if log_alpha >= 709.0 else float(np.expm1(log_alpha))

    return {
        "alpha_annual": alpha_annual,
        "beta": beta,
        "r_squared": r_squared,
    }


def build_factor_exposure_summary(data_dir: Path, output_path: Path) -> pd.DataFrame:
    returns_map = load_provider_return_series(data_dir)
    market = build_market_proxy(returns_map)

    rows = []
    for provider, provider_returns in returns_map.items():
        fit = _ols_alpha_beta(provider_returns, market)
        rows.append(
            {
                "provider": provider,
                "alpha_annual": round(float(fit["alpha_annual"]), 6),
                "beta": round(float(fit["beta"]), 6),
                "r_squared": round(float(fit["r_squared"]), 6),
                "model": "CAPM (market proxy)",
            }
        )

    df = pd.DataFrame(rows).sort_values("r_squared", ascending=False).reset_index(drop=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    return df
