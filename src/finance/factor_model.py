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
    if not (np.isfinite(x_mean) and np.isfinite(y_mean)):
        return {"alpha_annual": 0.0, "beta": 0.0, "r_squared": 0.0}

    x_centered = x_vals - x_mean
    y_centered = y_vals - y_mean
    x_scale = float(np.max(np.abs(x_centered)))
    y_scale = float(np.max(np.abs(y_centered)))
    if not (np.isfinite(x_scale) and np.isfinite(y_scale)):
        return {"alpha_annual": 0.0, "beta": 0.0, "r_squared": 0.0}

    x_u = x_centered / x_scale if x_scale > 0.0 else np.zeros_like(x_centered)
    scaled_var_x = float(np.mean(x_u ** 2))
    scaled_std_x = float(np.sqrt(scaled_var_x))
    if (
        x_scale == 0.0
        or not np.isfinite(scaled_var_x)
        or (x_scale * scaled_std_x) <= 1e-9
    ):
        beta = 0.0
        alpha_daily = y_mean
        r_squared = 0.0
    elif y_scale == 0.0:
        beta = 0.0
        alpha_daily = y_mean
        r_squared = 0.0
    else:
        y_u = y_centered / y_scale
        scaled_cov = float(np.mean(x_u * y_u))
        scaled_beta = scaled_cov / scaled_var_x
        beta = float(scaled_beta * (y_scale / x_scale))
        if not np.isfinite(beta):
            return {"alpha_annual": 0.0, "beta": 0.0, "r_squared": 0.0}
        alpha_daily = y_mean - beta * x_mean
        y_u_hat = scaled_beta * x_u
        ss_res_u = float(np.sum((y_u - y_u_hat) ** 2))
        ss_tot_u = float(np.sum(y_u ** 2))
        scaled_std_y = float(np.sqrt(np.mean(y_u ** 2)))
        if not np.isfinite(ss_tot_u) or (y_scale * scaled_std_y) <= 1e-9:
            r_squared = 0.0
        else:
            r_squared = float(min(1.0, max(0.0, 1.0 - ss_res_u / ss_tot_u)))

    if not np.isfinite(alpha_daily):
        alpha_annual = 0.0
    elif alpha_daily <= -1.0:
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
