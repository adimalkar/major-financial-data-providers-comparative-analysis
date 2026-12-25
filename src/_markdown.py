"""Markdown table serialization helper without requiring optional tabulate."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _format_cell(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (float, np.floating)):
        return f"{float(value):g}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def dataframe_to_markdown(df: pd.DataFrame) -> str:
    """Render a DataFrame as a GitHub-Flavored Markdown table."""
    if df.empty and len(df.columns) == 0:
        return ""

    headers = [str(col).replace("|", "\\|").replace("\n", " ") for col in df.columns]
    rows = [
        [_format_cell(val) for val in row]
        for row in df.itertuples(index=False, name=None)
    ]
    is_numeric = [
        pd.api.types.is_numeric_dtype(df.iloc[:, i]) for i in range(len(df.columns))
    ]
    widths = [
        max([len(headers[i]), *(len(row[i]) for row in rows)], default=len(headers[i]))
        for i in range(len(headers))
    ]

    def _pad(text: str, width: int, right: bool) -> str:
        return text.rjust(width) if right else text.ljust(width)

    header_cells = [
        _pad(headers[i], widths[i], is_numeric[i]) for i in range(len(headers))
    ]
    header_line = "| " + " | ".join(header_cells) + " |"
    sep_cells = [
        ("-" * (widths[i] + 1) + ":")
        if is_numeric[i]
        else (":" + "-" * (widths[i] + 1))
        for i in range(len(headers))
    ]
    sep_line = "|" + "|".join(sep_cells) + "|"
    body_lines = [
        "| "
        + " | ".join(
            _pad(row[i], widths[i], is_numeric[i]) for i in range(len(headers))
        )
        + " |"
        for row in rows
    ]
    return "\n".join([header_line, sep_line, *body_lines])
