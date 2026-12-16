"""Deterministic, conservative cleaning plan used when the LLM is unavailable or fails.

It only applies low-risk fixes derived from the rule-based issue tags: it never drops
columns, never clips outliers, never drops sparse/outlier rows and only imputes columns
with few missing values. Every action is labelled so the report shows it was rule-based.
"""
from __future__ import annotations

MAX_IMPUTE_MISSING_PCT = 20.0
GROUP_IMPUTE_MAX_MISSING_PCT = 5.0
_TAG = " (rule-based fallback)"
_DISQUALIFYING_GROUP_ISSUES = {
    "constant_column",
    "composite_numeric_text",
    "numeric_values_with_units",
    "currency_values",
    "inconsistent_date_format",
    "similar_categories_present",
}


def _pick_group_by_column(annotated_profile: dict, target_col: str) -> str | None:
    """Pick the cleanest low-cardinality categorical column (e.g. TypeName) for grouped imputation."""
    candidates: list[tuple[int, str]] = []
    for col in annotated_profile.get("columns", []):
        name = col["column"]
        if name == target_col or name == "is_outlier" or name.endswith("_is_outlier"):
            continue
        if col.get("numeric_stats") is not None or col.get("looks_numeric_pct", 0) >= 20:
            continue
        issues = set(col.get("issues_detected", []))
        if issues & _DISQUALIFYING_GROUP_ISSUES:
            continue
        ns_missing = col.get("non_sparse_missing_count", col.get("missing_count", 0))
        if ns_missing > 0:
            continue
        ucount = col.get("unique_count", 0)
        if 3 <= ucount <= 15:
            candidates.append((ucount, name))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][1] if candidates else None


def build_fallback_plan(annotated_profile: dict) -> dict:
    actions: list[dict] = []
    row = annotated_profile.get("row_analysis") or {}
    empty_rows = row.get("fully_empty_rows", 0)
    sparse_rows = row.get("sparse_rows_over_50pct_blank", empty_rows)

    def add(column: str, action: str, reason: str, **params):
        actions.append({"column": column, "action": action, "reason": reason + _TAG, **params})

    if row.get("fully_empty_rows"):
        add("*", "drop_empty_rows", f"{row['fully_empty_rows']} fully blank rows")
    if row.get("exact_duplicate_rows"):
        add("*", "drop_duplicates", f"{row['exact_duplicate_rows']} exact duplicate rows")

    for col in annotated_profile.get("columns", []):
        name, issues = col["column"], col.get("issues_detected", [])
        numeric_after = col.get("numeric_stats") is not None
        if "non_sparse_missing_count" in col:
            remaining_rows = max(annotated_profile.get("row_count", 0) - sparse_rows, 0)
            missing = col["non_sparse_missing_count"]
        else:
            remaining_rows = max(annotated_profile.get("row_count", 0) - empty_rows, 0)
            missing = max(col.get("missing_count", 0) - empty_rows, 0)
        missing_pct = round(missing / remaining_rows * 100, 2) if remaining_rows else 0.0
        missing_ok = 0 < missing_pct <= MAX_IMPUTE_MISSING_PCT

        if "leading_trailing_whitespace" in issues:
            add(name, "strip_whitespace", "leading/trailing whitespace")
        if "inconsistent_casing" in issues:
            add(name, "normalize_casing", "same values differ only by letter case", casing="auto")
        if "similar_categories_present" in issues:
            add(name, "merge_similar_categories", "near-identical or truncated category labels")
        if "numeric_values_with_units" in issues:
            add(name, "extract_number", "numbers stored with units as text")
            numeric_after = True
        elif "currency_values" in issues:
            add(name, "extract_number", "currency-formatted numbers stored as text")
            numeric_after = True
        elif "composite_numeric_text" in issues:
            add(name, "split_composite_value", "compound numeric unit + descriptor values (e.g. '128GB SSD')")
        elif "numeric_stored_as_text" in issues or (
            "mixed_types_numeric_and_text" in issues and col.get("looks_numeric_pct", 0) >= 90
        ):
            add(name, "fix_dtype", "mostly numeric values stored as text", target_dtype="float")
            numeric_after = True
        if "inconsistent_date_format" in issues:
            add(name, "standardize_date_format", "mixed date formats", target_format="YYYY-MM-DD")
            numeric_after = False

        if missing_ok:
            group_col = _pick_group_by_column(annotated_profile, name) if missing_pct <= GROUP_IMPUTE_MAX_MISSING_PCT else None
            extra_kw = {"group_by": group_col} if group_col else {}
            if numeric_after:
                skew = (col.get("numeric_stats") or {}).get("skewness")
                impute_act = "impute_mean" if (skew is not None and abs(skew) <= 1.0) else "impute_median"
                add(name, impute_act, f"{missing_pct}% missing numeric values", **extra_kw)
            elif "inconsistent_date_format" not in issues:
                add(name, "impute_mode", f"{missing_pct}% missing categorical values", **extra_kw)
    return {"actions": actions}
