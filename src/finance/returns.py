"""Return-series loading and standardization helpers."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

from .._dates import normalize_date_series


def _to_datetime(series: pd.Series) -> pd.Series:
    return normalize_date_series(series)


def _normalize_returns(series: pd.Series) -> pd.Series:
    vals = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    # If values are likely in percent units, scale to decimal.
    if vals.abs().median(skipna=True) > 1:
        vals = vals / 100.0
    return vals


def _clean_return_series(series: pd.Series) -> pd.Series:
    clean = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    clean = clean[clean.index.notna()].dropna()
    if isinstance(clean.index, pd.DatetimeIndex) and clean.index.tz is not None:
        clean = clean.copy()
        clean.index = clean.index.tz_localize(None).normalize()
    elif (
        clean.index.dtype == object
        and len(clean.index) > 0
        and all(isinstance(v, (pd.Timestamp, datetime)) for v in clean.index)
        and any(getattr(v, "tzinfo", None) is not None for v in clean.index)
    ):
        clean = clean.copy()
        clean.index = pd.DatetimeIndex(
            [
                pd.Timestamp(v).tz_localize(None).normalize()
                if getattr(v, "tzinfo", None) is not None
                else pd.Timestamp(v).normalize()
                for v in clean.index
            ]
        )
    if clean.index.has_duplicates:
        clean = clean.groupby(level=0).mean()
    return clean.sort_index()


def _clean_adjustment_factor(
    work: pd.DataFrame, col: str, id_col: str | None
) -> pd.Series:
    raw = pd.to_numeric(work[col], errors="coerce")
    valid = raw.where(np.isfinite(raw) & (raw > 0))
    if id_col is not None:
        valid = valid.groupby(work[id_col], sort=False).ffill()
        valid = valid.groupby(work[id_col], sort=False).bfill()
    else:
        valid = valid.ffill().bfill()
    return valid.fillna(1.0)


def _build_compustat_returns(df: pd.DataFrame) -> pd.Series:
    work = df.copy()
    work["datadate"] = _to_datetime(work["datadate"])
    work["prccd"] = pd.to_numeric(work["prccd"], errors="coerce")
    work = work.dropna(subset=["datadate", "prccd"])
    work = work[np.isfinite(work["prccd"]) & (work["prccd"] > 0)]
    if work.empty:
        return pd.Series(dtype=float)

    id_col = "gvkey" if "gvkey" in work.columns else ("tic" if "tic" in work.columns else None)
    if id_col is not None:
        work = work.sort_values([id_col, "datadate"])
    else:
        work = work.sort_values("datadate")

    adj_price = work["prccd"].astype(float)
    if "ajexdi" in work.columns:
        adj_price = adj_price / _clean_adjustment_factor(work, "ajexdi", id_col)
    if "trfd" in work.columns:
        adj_price = adj_price * _clean_adjustment_factor(work, "trfd", id_col)
    work["adj_price"] = adj_price
    work = work[np.isfinite(work["adj_price"]) & (work["adj_price"] > 0)]
    if work.empty:
        return pd.Series(dtype=float)

    if id_col is not None:
        per_sec = (
            work.groupby([id_col, "datadate"], as_index=False)["adj_price"]
            .mean()
            .sort_values([id_col, "datadate"])
        )
        per_sec["ret"] = per_sec.groupby(id_col)["adj_price"].pct_change()
        daily_ret = per_sec.groupby("datadate", as_index=True)["ret"].mean()
    else:
        daily = work.groupby("datadate", as_index=True)["adj_price"].mean()
        daily_ret = daily.pct_change()

    return _clean_return_series(daily_ret)


def load_provider_return_series(data_dir: Path) -> Dict[str, pd.Series]:
    yahoo = pd.read_csv(data_dir / "yahoo_portfolio_history.csv")
    crsp = pd.read_csv(data_dir / "crsp_portfolio_history.csv")
    comp = pd.read_csv(data_dir / "compustat_daily_prices.csv")

    y_date_col = "Date" if "Date" in yahoo.columns else "date"
    c_date_col = "date"

    y = pd.Series(_normalize_returns(yahoo["returns"]).values, index=_to_datetime(yahoo[y_date_col]), name="Yahoo")
    c = pd.Series(_normalize_returns(crsp["returns"]).values, index=_to_datetime(crsp[c_date_col]), name="CRSP")
    p = _build_compustat_returns(comp)
    p.name = "Compustat"

    series_map = {
        "Yahoo": _clean_return_series(y).rename("Yahoo"),
        "CRSP": _clean_return_series(c).rename("CRSP"),
        "Compustat": _clean_return_series(p).rename("Compustat"),
    }
    return series_map


def build_market_proxy(provider_returns: Dict[str, pd.Series]) -> pd.Series:
    if not provider_returns:
        return pd.Series(dtype=float, name="market_proxy")
    cleaned = [_clean_return_series(s).rename(name) for name, s in provider_returns.items()]
    aligned = pd.concat(cleaned, axis=1, join="outer")
    return aligned.mean(axis=1, skipna=True).dropna().rename("market_proxy")
