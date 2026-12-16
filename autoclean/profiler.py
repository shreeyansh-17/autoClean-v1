"""Generates a compact, LLM-friendly statistical profile of a DataFrame."""
from __future__ import annotations

import re

import pandas as pd

from config import MAX_SAMPLE_VALUES
from autoclean.row_analyzer import find_duplicate_rows, find_sparse_rows

_GROUPED_THOUSANDS_RE = re.compile(r"^\s*[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*$")


def _strip_grouped_thousands(series: pd.Series) -> pd.Series:
    """Strip commas only from numbers formatted with standard 3-digit grouping (e.g. '1,300')."""
    return series.map(
        lambda v: v.replace(",", "").strip()
        if isinstance(v, str) and _GROUPED_THOUSANDS_RE.match(v)
        else v
    )


def _sample_values(series: pd.Series, n: int = MAX_SAMPLE_VALUES) -> list:
    non_null = series.dropna()
    if non_null.empty:
        return []
    sample = non_null.sample(min(n, len(non_null)), random_state=42)
    return [str(v) for v in sample.tolist()]


def is_discrete_tier_column(series: pd.Series) -> bool:
    """True when a numeric series represents repeating discrete tiers (e.g. RAM 4/8/16/32/64 GB).

    Isolated order-of-magnitude sentinels (e.g. 9999 next to 1..8) return False so real errors
    are still caught.
    """
    valid = pd.to_numeric(series, errors="coerce").dropna()
    n = len(valid)
    if n < 30:
        return False
    uniq = sorted(float(v) for v in valid.unique())
    k = len(uniq)
    if not (2 <= k <= 15 and (k / n) <= 0.05):
        return False
    if k >= 3 and uniq[-2] > 0 and uniq[-1] > 4 * uniq[-2]:
        return False
    if k >= 3 and uniq[1] > 0 and uniq[0] < 0 and abs(uniq[0]) > 4 * abs(uniq[-1]):
        return False
    return True


def _numeric_profile(series: pd.Series) -> dict:
    numeric = pd.to_numeric(series, errors="coerce")
    valid = numeric.dropna()
    if valid.empty:
        return {}
    q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
    iqr = q3 - q1
    # Use extreme 3*IQR bounds to avoid flagging genuine upper tiers/tails as anomalies
    lower, upper = q1 - 3.0 * iqr, q3 + 3.0 * iqr
    outlier_count = 0 if is_discrete_tier_column(valid) else int(((valid < lower) | (valid > upper)).sum())
    skew_val = round(float(valid.skew()), 4) if len(valid) >= 3 else 0.0
    if pd.isna(skew_val):
        skew_val = 0.0
    return {
        "min": float(valid.min()),
        "max": float(valid.max()),
        "mean": round(float(valid.mean()), 4),
        "std": round(float(valid.std()), 4) if len(valid) > 1 else 0.0,
        "skewness": skew_val,
        "outlier_count": outlier_count,
    }


def profile_column(series: pd.Series, col_name: str, non_sparse_series: pd.Series | None = None) -> dict:
    """Build a profile dict for a single column."""
    total = len(series)
    missing = int(series.isna().sum())
    missing_pct = round((missing / total) * 100, 2) if total else 0.0

    profile = {
        "column": col_name,
        "dtype": str(series.dtype),
        "missing_count": missing,
        "missing_pct": missing_pct,
        "unique_count": int(series.nunique(dropna=True)),
        "sample_values": _sample_values(series),
    }

    if non_sparse_series is not None:
        ns_total = len(non_sparse_series)
        ns_missing = int(non_sparse_series.isna().sum())
        profile["non_sparse_missing_count"] = ns_missing
        profile["non_sparse_missing_pct"] = round((ns_missing / ns_total) * 100, 2) if ns_total else 0.0

    if pd.api.types.is_bool_dtype(series):
        pass
    elif pd.api.types.is_numeric_dtype(series):
        profile["numeric_stats"] = _numeric_profile(series)
    elif pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
        # Detect if the "object" column is actually numeric-looking (incl. grouped thousands) stored as text
        coerced = pd.to_numeric(_strip_grouped_thousands(series), errors="coerce")
        looks_numeric_pct = round(coerced.notna().sum() / max(total - missing, 1) * 100, 1)
        profile["looks_numeric_pct"] = looks_numeric_pct

    return profile


def profile_dataframe(df: pd.DataFrame) -> dict:
    """Build the full dataset profile: shape, duplicates, and per-column stats."""
    # ignores index-like columns (e.g. "Unnamed: 0") that would hide real duplicates
    duplicate_rows = int(find_duplicate_rows(df).sum())
    non_sparse_df = df.loc[~find_sparse_rows(df)]

    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "duplicate_row_count": duplicate_rows,
        "columns": [profile_column(df[col], col, non_sparse_df[col]) for col in df.columns],
    }
