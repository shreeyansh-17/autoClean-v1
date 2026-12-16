"""Rule-based pre-LLM issue detection. Flags candidate problems from the profile."""
from __future__ import annotations

from difflib import SequenceMatcher
import re

import pandas as pd

_DATE_PATTERNS = [
    re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$"),  # 2023-01-05 / ISO timestamp
    re.compile(r"^\d{4}/\d{2}/\d{2}$"),                                  # 2023/01/05
    re.compile(r"^\d{2}/\d{2}/\d{4}$"),                                  # 01/05/2023
    re.compile(r"^\d{2}-\d{2}-\d{4}$"),                                  # 01-05-2023
    re.compile(r"^\d{2}\.\d{2}\.\d{4}$"),                                # 01.05.2023
    re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{2,4}$"),                        # 01-Jul-22 / 01-Jul-2022
    re.compile(r"^\d{1,2}(?:st|nd|rd|th)? \w+ \d{4}$", re.IGNORECASE),   # 5th Jan 2023
    re.compile(r"^\w+ \d{1,2},? \d{4}$", re.IGNORECASE),                 # Jan 5, 2023
]


def _detect_date_format_inconsistency(series: pd.Series) -> bool:
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    matched_patterns = set()
    for val in non_null.sample(min(30, len(non_null)), random_state=42):
        for i, pattern in enumerate(_DATE_PATTERNS):
            if pattern.match(val.strip()):
                matched_patterns.add(i)
                break
    return len(matched_patterns) > 1


def _detect_casing_inconsistency(series: pd.Series) -> bool:
    """True if distinct values collapse when lowercased (e.g. 'Dell' / 'DELL').

    Uses every unique value; checking only a prefix made high-cardinality columns
    always look inconsistent.
    """
    uniques = pd.Series(series.dropna().astype(str).unique())
    if uniques.empty:
        return False
    return uniques.str.lower().nunique() < len(uniques)


_NUMBER_WITH_UNIT = re.compile(r"^\s*[-+]?\d[\d,]*\.?\d*\s*[A-Za-z]+\s*$")
_CURRENCY_VALUE_RE = re.compile(r"^\s*[$€£¥₹]\s*[-+]?\d[\d,]*\.?\d*(?:\s*\[[^\]]*\])?\s*$")
_COMPOSITE_VALUE_RE = re.compile(r"^\s*([-+]?\d[\d,]*\.?\d*)\s*([A-Za-z]+)\s+(.+?)\s*$")


def _detect_numeric_with_unit(series: pd.Series) -> bool:
    """True if >= 80% of values look like '8GB' / '1.37kg' (number glued to a unit)."""
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    return non_null.map(lambda v: bool(_NUMBER_WITH_UNIT.match(v))).mean() >= 0.8


def _detect_currency_values(series: pd.Series) -> bool:
    """True if >= 60% of values carry a currency symbol like '$780,000,000' or '₹40,000'."""
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    return non_null.map(lambda v: bool(_CURRENCY_VALUE_RE.match(v))).mean() >= 0.6


def _detect_composite_values(series: pd.Series) -> bool:
    """True if >= 60% of values look like '<number><unit> <descriptor>' (e.g. '128GB SSD')."""
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    return non_null.map(lambda v: bool(_COMPOSITE_VALUE_RE.match(v))).mean() >= 0.6


_DIGIT_TOKEN_RE = re.compile(r"\d+")


def is_spec_category_column(unique_values) -> bool:
    """True if >= 50% of non-empty unique category strings contain numeric spec tokens/IDs."""
    vals = [str(v).strip() for v in unique_values if str(v).strip()]
    if not vals:
        return False
    return (sum(bool(_DIGIT_TOKEN_RE.search(v)) for v in vals) / len(vals)) >= 0.5


def are_similar_categories(a: str, b: str, threshold: float = 0.85) -> bool:
    """True when two labels represent a likely typo or mid-word truncation rather than distinct variants."""
    low_a = a.strip().lower()
    low_b = b.strip().lower()
    if low_a == low_b:
        return False
    if _DIGIT_TOKEN_RE.findall(low_a) != _DIGIT_TOKEN_RE.findall(low_b):
        return False
    shorter, longer = (low_a, low_b) if len(low_a) <= len(low_b) else (low_b, low_a)
    # Adding a separate word/edition token after whitespace (e.g. 'Windows 10' -> 'Windows 10 S')
    # denotes a distinct variant, not a mid-word truncation or typo.
    if longer.startswith(shorter + " "):
        return False
    if len(shorter) >= 5 and longer.startswith(shorter) and (len(longer) - len(shorter)) <= 3:
        return True
    return min(len(low_a), len(low_b)) >= 5 and SequenceMatcher(None, low_a, low_b).ratio() >= threshold


def _detect_similar_categories(series: pd.Series) -> bool:
    """True if a low/medium-cardinality text column contains likely typos or prefix truncations.

    Never flags differences between distinct numeric specs/models (e.g. '2880x1800' vs '2560x1600'
    or 'GTX 1050' vs 'GTX 1060') or edition suffixes (e.g. 'Windows 10' vs 'Windows 10 S').
    """
    non_null = series.dropna().astype(str).str.strip()
    if non_null.empty:
        return False
    uniques = list(dict.fromkeys(v for v in non_null if v))
    if not (2 <= len(uniques) <= 50):
        return False
    # Ignore predominantly numeric, spec-dimension, currency, or composite columns
    if _detect_currency_values(non_null) or _detect_numeric_with_unit(non_null) or _detect_composite_values(non_null):
        return False
    if is_spec_category_column(uniques):
        return False

    for i in range(len(uniques)):
        for j in range(i + 1, len(uniques)):
            if are_similar_categories(uniques[i], uniques[j]):
                return True
    return False


def _detect_whitespace_issues(series: pd.Series) -> bool:
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    return non_null.apply(lambda v: v != v.strip()).any()


def detect_column_issues(series: pd.Series, col_profile: dict) -> list[str]:
    """Return a list of issue tags for one column, given its profile."""
    issues = []
    col_name = str(col_profile.get("column", ""))
    is_audit_flag = col_name == "is_outlier" or col_name.endswith("_is_outlier")

    if col_profile["missing_pct"] > 0:
        issues.append("missing_values")

    if not is_audit_flag and col_profile["unique_count"] <= 1 and len(series) > 1:
        issues.append("constant_column")

    is_text_col = pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)
    if is_text_col:
        looks_numeric_pct = col_profile.get("looks_numeric_pct", 0)
        if 0 < looks_numeric_pct < 100:
            issues.append("mixed_types_numeric_and_text")
        elif looks_numeric_pct == 100 and col_profile["unique_count"] > 0:
            issues.append("numeric_stored_as_text")  # every value is a number but the dtype is text

        if _detect_numeric_with_unit(series):
            issues.append("numeric_values_with_units")

        if _detect_currency_values(series):
            issues.append("currency_values")

        if _detect_composite_values(series):
            issues.append("composite_numeric_text")

        if _detect_date_format_inconsistency(series):
            issues.append("inconsistent_date_format")

        if _detect_casing_inconsistency(series):
            issues.append("inconsistent_casing")

        if _detect_similar_categories(series):
            issues.append("similar_categories_present")

        if _detect_whitespace_issues(series):
            issues.append("leading_trailing_whitespace")

    numeric_stats = col_profile.get("numeric_stats")
    if numeric_stats and numeric_stats.get("outlier_count", 0) > 0:
        issues.append("outliers_present")

    return issues


def detect_issues(df: pd.DataFrame, dataset_profile: dict) -> dict:
    """Attach detected issue tags to each column's profile and flag dataset-level issues.

    Returns a dict: {"dataset_issues": [...], "columns": [profile_with_issues, ...]}
    """
    dataset_issues = []
    if dataset_profile["duplicate_row_count"] > 0:
        dataset_issues.append(
            f"{dataset_profile['duplicate_row_count']} duplicate rows detected"
        )

    enriched_columns = []
    for col_profile in dataset_profile["columns"]:
        col_name = col_profile["column"]
        issues = detect_column_issues(df[col_name], col_profile)
        enriched_columns.append({**col_profile, "issues_detected": issues})

    return {"dataset_issues": dataset_issues, "columns": enriched_columns}
