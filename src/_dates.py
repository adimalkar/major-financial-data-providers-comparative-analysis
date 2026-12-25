"""Shared date and timezone normalization helpers."""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd

_TZ_SUFFIX_RE = re.compile(
    r"(\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)\s*(?:Z|UTC|GMT|[+-]\d{2}:?\d{2})$",
    re.IGNORECASE,
)


def normalize_timestamp(value: object) -> Optional[pd.Timestamp]:
    """Parse a scalar date-like value into a tz-naive midnight Timestamp, or None."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, str):
        value = _TZ_SUFFIX_RE.sub(r"\1", value.strip())
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    ts = pd.Timestamp(parsed)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts.normalize()


def normalize_date_series(series: pd.Series) -> pd.Series:
    """Parse a Series of dates/timestamps into tz-naive midnight datetime64[ns]."""
    if series.empty:
        return pd.Series([], index=series.index, dtype="datetime64[ns]")

    if pd.api.types.is_datetime64_any_dtype(series):
        dt = pd.to_datetime(series, errors="coerce")
        if getattr(dt.dt, "tz", None) is not None:
            dt = dt.dt.tz_localize(None)
        return dt.dt.normalize()

    non_null = series.dropna()
    if non_null.empty:
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    if non_null.map(lambda v: isinstance(v, str)).all():
        cleaned = series.astype("string").str.strip().str.replace(
            _TZ_SUFFIX_RE, r"\1", regex=True
        )
        try:
            dt = pd.to_datetime(cleaned, format="mixed", errors="coerce")
        except ValueError:
            parsed = series.map(normalize_timestamp)
            return pd.to_datetime(parsed, errors="coerce").dt.normalize()
        if getattr(dt.dt, "tz", None) is not None:
            dt = dt.dt.tz_localize(None)
        return dt.dt.normalize()

    parsed = series.map(normalize_timestamp)
    return pd.to_datetime(parsed, errors="coerce").dt.normalize()
