"""Applies validated cleaning actions to a DataFrame. Pure pandas, no LLM calls here."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from autoclean import row_analyzer as ra
from autoclean.issue_detector import are_similar_categories, is_spec_category_column
from autoclean.validator import DATE_FORMATS, CleaningAction

class ExecutionLog(dict):
    """Simple record of what happened when applying one action."""


def _drop_rows_by_mask(df: pd.DataFrame, mask: pd.Series, **extra) -> tuple[pd.DataFrame, ExecutionLog]:
    """Remove rows where mask is True; record which row labels went (for the removed-rows audit file)."""
    removed = list(df.index[mask])
    detail = ExecutionLog(rows_removed=len(removed), **extra)
    detail["_removed_index"] = removed  # underscore keys are internal: not printed in report/CLI
    return df.loc[~mask].copy(), detail


def _drop_duplicates(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    # Ignores index-like columns (e.g. 'Unnamed: 0') which would make every row look unique.
    return _drop_rows_by_mask(df, ra.find_duplicate_rows(df))


def _drop_empty_rows(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    return _drop_rows_by_mask(df, ra.find_empty_rows(df))


def _drop_sparse_rows(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    threshold = action.threshold if action.threshold is not None else ra.DEFAULT_SPARSE_THRESHOLD
    return _drop_rows_by_mask(df, ra.find_sparse_rows(df, threshold), max_blank_fraction=threshold)


def _drop_near_duplicate_rows(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    return _drop_rows_by_mask(df, ra.find_near_duplicate_rows(df))


def _drop_outlier_rows(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    min_cols = action.min_outlier_cols if action.min_outlier_cols is not None else ra.DEFAULT_MIN_OUTLIER_COLS
    return _drop_rows_by_mask(df, ra.find_outlier_rows(df, min_cols), min_outlier_cols=min_cols)


def _drop_rows_if_missing(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    before = len(df)
    df = df.dropna(subset=[action.column])
    return df, ExecutionLog(rows_removed=before - len(df))


def _numeric_or_raise(df: pd.DataFrame, col: str) -> pd.Series:
    """Numeric view of a column, failing only if >50% of non-null values are non-numeric.

    Tolerates a minority of footnote/text values (e.g. '1[4]', '$780') by coercing
    them to NaN. Fails loudly only when the majority would be lost, since imputing
    a mostly-text column with the mean is meaningless.
    """
    numeric = pd.to_numeric(df[col], errors="coerce")
    lost = int((numeric.isna() & df[col].notna()).sum())
    total_non_null = int(df[col].notna().sum())
    if total_non_null > 0 and lost / total_non_null > 0.5:
        raise ValueError(
            f"column '{col}' has {lost}/{total_non_null} non-numeric value(s); "
            "mean/median imputation refused (>50% of data would be lost; "
            "use fix_dtype first, or impute_mode / impute_constant)"
        )
    return numeric


def _group_impute_numeric(
    df: pd.DataFrame, numeric: pd.Series, col: str, group_by: str | None, stat: str
) -> tuple[pd.Series, float, int]:
    """Fill missing numeric values globally or per group_by category with global fallback."""
    global_fill = numeric.mean() if stat == "mean" else numeric.median()
    count = int(df[col].isna().sum())
    if group_by and group_by in df.columns and group_by != col:
        grouped = numeric.groupby(df[group_by]).transform(stat)
        filled = numeric.fillna(grouped).fillna(global_fill)
    else:
        filled = numeric.fillna(global_fill)
    return filled, float(global_fill), count


def _record_imputations(was_missing: pd.Series, filled: pd.Series, limit: int = 25) -> list[dict]:
    """Capture an audit list of imputed rows (row_index, row_position, old_value=None, new_value)."""
    records: list[dict] = []
    for pos, (idx, is_na) in enumerate(was_missing.items()):
        if not is_na:
            continue
        new_val = filled.iloc[pos]
        if pd.isna(new_val):
            continue
        if hasattr(new_val, "item"):
            new_val = new_val.item()
        row_id = int(idx) if isinstance(idx, (int, np.integer)) else str(idx)
        records.append({
            "row_index": row_id,
            "row_position": pos,
            "old_value": None,
            "new_value": new_val,
        })
        if len(records) >= limit:
            break
    return records


def _impute_mean(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    was_missing = df[col].isna()
    numeric = _numeric_or_raise(df, col)
    filled, fill, count = _group_impute_numeric(df, numeric, col, action.group_by, "mean")
    df[col] = filled
    extra = {"group_by": action.group_by} if action.group_by else {}
    records = _record_imputations(was_missing, filled)
    if records:
        extra["imputed_records"] = records
    return df, ExecutionLog(values_filled=count, fill_value=round(fill, 4), **extra)


def _impute_median(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    was_missing = df[col].isna()
    numeric = _numeric_or_raise(df, col)
    filled, fill, count = _group_impute_numeric(df, numeric, col, action.group_by, "median")
    df[col] = filled
    extra = {"group_by": action.group_by} if action.group_by else {}
    records = _record_imputations(was_missing, filled)
    if records:
        extra["imputed_records"] = records
    return df, ExecutionLog(values_filled=count, fill_value=round(fill, 4), **extra)


def _impute_mode(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    was_missing = df[col].isna()
    mode_vals = df[col].mode(dropna=True)
    if mode_vals.empty:
        return df, ExecutionLog(values_filled=0, note="no mode available")
    global_fill = mode_vals.iloc[0]
    count = int(was_missing.sum())
    if action.group_by and action.group_by in df.columns and action.group_by != col:
        group_modes = df.groupby(action.group_by)[col].transform(
            lambda s: s.mode(dropna=True).iloc[0] if not s.mode(dropna=True).empty else global_fill
        )
        filled = df[col].fillna(group_modes).fillna(global_fill)
        df[col] = filled
        extra: dict = {"group_by": action.group_by}
        records = _record_imputations(was_missing, filled)
        if records:
            extra["imputed_records"] = records
        return df, ExecutionLog(values_filled=count, fill_value=str(global_fill), **extra)
    filled = df[col].fillna(global_fill)
    df[col] = filled
    extra = {}
    records = _record_imputations(was_missing, filled)
    if records:
        extra["imputed_records"] = records
    return df, ExecutionLog(values_filled=count, fill_value=str(global_fill), **extra)


def _impute_constant(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    was_missing = df[col].isna()
    fill = action.fill_value if action.fill_value is not None else ""
    count = int(was_missing.sum())
    if pd.api.types.is_numeric_dtype(df[col]):
        # keep a numeric column numeric: convert the fill value or refuse
        try:
            fill = float(fill)
        except (TypeError, ValueError):
            raise ValueError(f"fill_value {fill!r} is not numeric but column '{col}' is numeric")
        if pd.api.types.is_integer_dtype(df[col]) and fill.is_integer():
            fill = int(fill)
    filled = df[col].fillna(fill)
    df[col] = filled
    extra = {}
    records = _record_imputations(was_missing, filled)
    if records:
        extra["imputed_records"] = records
    return df, ExecutionLog(values_filled=count, fill_value=fill, **extra)


_PROTECTED_NUMERIC_NAME_RE = re.compile(
    r"(?:^|_)(?:ram|memory|inches|screen|size|width|height|weight|price|salary|cost|revenue|income|amount|fee)(?:$|_)",
    re.IGNORECASE,
)


def _outlier_bounds(numeric: pd.Series, method: str, k: float) -> tuple[float, float]:
    """Compute (lower, upper) outlier fences for IQR or z-score detection."""
    if method == "zscore":
        mean, std = numeric.mean(), numeric.std()
        return float(mean - k * std), float(mean + k * std)
    q1, q3 = numeric.quantile(0.25), numeric.quantile(0.75)
    iqr = q3 - q1
    return float(q1 - k * iqr), float(q3 + k * iqr)


def _should_refuse_clip(col: str, numeric: pd.Series, method: str, k: float) -> str | None:
    """Block arbitrary IQR/tail clamping on discrete tiers or genuine skewed/spec distributions."""
    valid = numeric.dropna()
    n = len(valid)
    if n < 30:
        return None
    nunique = int(valid.nunique())
    if nunique <= 25 and (nunique / n) <= 0.05:
        return (
            f"column '{col}' holds discrete/repeating tiers ({nunique} unique values across {n} rows); "
            "use 'flag_outliers' instead of snapping values to an arbitrary fence"
        )
    skew = float(valid.skew()) if n >= 3 else 0.0
    if not pd.isna(skew) and abs(skew) > 1.5 and method == "iqr":
        return (
            f"column '{col}' is strongly skewed (skew={skew:.2f}); IQR clipping would distort genuine tail values "
            "(use 'flag_outliers' instead)"
        )
    if k < 3.0 and _PROTECTED_NUMERIC_NAME_RE.search(col.strip()):
        return (
            f"column '{col}' looks like a hardware spec or monetary measure; refusing multiplier={k} clamping "
            "(use 'flag_outliers' instead)"
        )
    return None


def _clip_outliers(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """Winsorise extreme values. Default is 3*IQR (or |z| > 3), refusing discrete tiers & skewed specs."""
    col = action.column
    method = (action.method or "iqr").lower()
    k = action.multiplier if action.multiplier is not None else 3.0
    numeric = _numeric_or_raise(df, col)
    refusal = _should_refuse_clip(col, numeric, method, k)
    if refusal:
        raise ValueError(refusal)
    lower, upper = _outlier_bounds(numeric, method, k)
    clipped_count = int(((numeric < lower) | (numeric > upper)).sum())
    df[col] = numeric.clip(lower=lower, upper=upper)
    return df, ExecutionLog(
        method=method, multiplier=k, values_clipped=clipped_count,
        lower=round(lower, 4), upper=round(upper, 4),
    )


def _flag_outliers(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """Non-destructively flag outliers in `<col>_is_outlier` and aggregate `is_outlier` without mutating values."""
    col = action.column
    method = (action.method or "iqr").lower()
    k = action.multiplier if action.multiplier is not None else 3.0
    numeric = _numeric_or_raise(df, col)
    lower, upper = _outlier_bounds(numeric, method, k)
    mask = ((numeric < lower) | (numeric > upper)).fillna(False).astype(bool)
    flag_col = f"{col}_is_outlier"
    df[flag_col] = mask
    df["is_outlier"] = (df["is_outlier"].astype(bool) | mask) if "is_outlier" in df.columns else mask
    flagged_count = int(mask.sum())
    return df, ExecutionLog(
        method=method,
        multiplier=k,
        values_flagged=flagged_count,
        flag_column=flag_col,
        lower=round(lower, 4),
        upper=round(upper, 4),
    )


def _drop_column(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    df = df.drop(columns=[action.column])
    return df, ExecutionLog(column_dropped=action.column)


def _strip_whitespace(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """Trim leading/trailing whitespace and collapse repeated internal spaces."""
    col = action.column
    before = df[col].astype(str)
    df[col] = df[col].apply(lambda v: re.sub(r"\s+", " ", v.strip()) if isinstance(v, str) else v)
    changed = int(((before != df[col].astype(str)) & df[col].notna()).sum())  # NaN != NaN must not count
    return df, ExecutionLog(values_changed=changed)


def _normalize_casing(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """casing='auto' (default) merges case-variants of the same value to its most common
    spelling ('Dell'/'DELL'/'dell' -> 'Dell') and leaves everything else alone, so
    'Intel Core i5 2.3GHz' is not mangled into 'Intel Core I5 2.3Ghz'.
    'lower' / 'upper' / 'title' force a blanket case change.
    """
    col = action.column
    casing = (action.casing or "auto").lower()
    before = df[col].astype(str)

    if casing == "auto":
        s = df[col]
        non_null = s.dropna().astype(str)
        counts = non_null.value_counts()  # count desc, then first appearance
        canonical = {}
        for value in counts.index:
            canonical.setdefault(value.lower(), value)
        df[col] = s.map(lambda v: canonical.get(v.lower(), v) if isinstance(v, str) else v)
    else:
        def apply_case(v):
            if not isinstance(v, str):
                return v
            return {"upper": v.upper, "title": v.title}.get(casing, v.lower)()
        df[col] = df[col].apply(apply_case)

    changed = int(((before != df[col].astype(str)) & df[col].notna()).sum())  # NaN != NaN must not count
    return df, ExecutionLog(values_changed=changed, casing=casing)


_NUMERIC_DATE_RE = re.compile(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\s*$")


def _infer_dayfirst(values: pd.Series) -> tuple[bool, int]:
    """Decide DD/MM vs MM/DD from the data itself. Returns (dayfirst, ambiguous_count).

    A first part > 12 can only be a day; a second part > 12 can only be a day-in-second-place.
    If neither ever happens every numeric date is ambiguous and we fall back to month-first
    (pandas' default) — the caller reports the ambiguity instead of hiding it.
    """
    first_gt12 = second_gt12 = ambiguous = 0
    for v in values.dropna().astype(str):
        m = _NUMERIC_DATE_RE.match(v)
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12:
            first_gt12 += 1
        elif b > 12:
            second_gt12 += 1
        elif a != b:
            ambiguous += 1
    if first_gt12 and not second_gt12:
        return True, 0
    if second_gt12 and not first_gt12:
        return False, 0
    return False, ambiguous


def _standardize_date_format(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    target = action.target_format or "YYYY-MM-DD"
    out_fmt = DATE_FORMATS[target]

    if action.dayfirst is not None:
        dayfirst, ambiguous, order = action.dayfirst, 0, "specified"
    else:
        dayfirst, ambiguous = _infer_dayfirst(df[col])
        order = "inferred"

    parsed = pd.to_datetime(df[col], errors="coerce", format="mixed", dayfirst=dayfirst)
    failed = int(parsed.isna().sum() - df[col].isna().sum())
    df[col] = parsed.dt.strftime(out_fmt)
    detail = ExecutionLog(
        target_format=target, day_first=dayfirst, order=order, unparseable_values=max(failed, 0),
    )
    if ambiguous:
        detail["ambiguous_dates_assumed_month_first"] = ambiguous
    return df, detail


_TRUE = {"true", "t", "yes", "y", "1", "1.0"}
_FALSE = {"false", "f", "no", "n", "0", "0.0"}


def _to_bool(series: pd.Series) -> tuple[pd.Series, int]:
    """Map common true/false spellings; missing stays missing (<NA>), never True."""
    present = series.notna()
    text = series[present].astype(str).str.strip().str.lower()
    result = pd.Series(pd.NA, index=series.index, dtype="boolean")
    result[text.index[text.isin(_TRUE)]] = True
    result[text.index[text.isin(_FALSE)]] = False
    unrecognised = int((present & result.isna()).sum())
    return result, unrecognised


_GROUPED_THOUSANDS_RE = re.compile(r"^\s*[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*$")


def _strip_grouped_thousands(series: pd.Series) -> pd.Series:
    """Strip commas only from numbers formatted with standard 3-digit grouping (e.g. '1,300')."""
    return series.map(
        lambda v: v.replace(",", "").strip()
        if isinstance(v, str) and _GROUPED_THOUSANDS_RE.match(v)
        else v
    )


def _fix_dtype(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    col = action.column
    target = (action.target_dtype or "str").lower()
    before_na = int(df[col].isna().sum())

    try:
        if target in ("int", "int64"):
            df[col] = pd.to_numeric(_strip_grouped_thousands(df[col]), errors="coerce").astype("Int64")
        elif target in ("float", "float64"):
            df[col] = pd.to_numeric(_strip_grouped_thousands(df[col]), errors="coerce")
        elif target in ("str", "string", "object"):
            # keep missing values missing (astype(str) would turn them into the text "nan")
            df[col] = df[col].map(lambda v: v if pd.isna(v) else str(v))
        elif target in ("bool", "boolean"):
            converted, bad = _to_bool(df[col])
            if bad:
                return df, ExecutionLog(error=f"{bad} value(s) in '{col}' are not recognisable true/false values; column left unchanged")
            df[col] = converted
        else:
            return df, ExecutionLog(error=f"Unsupported target_dtype '{target}'")
    except Exception as e:
        return df, ExecutionLog(error=f"fix_dtype failed: {e}")

    after_na = int(df[col].isna().sum())
    return df, ExecutionLog(target_dtype=target, new_nulls_introduced=max(after_na - before_na, 0))


_UNIT_RE = re.compile(r"^\s*([-+]?\d[\d,]*\.?\d*)\s*([A-Za-z]+)\s*$")
# Currency prefix pattern and footnote/annotation suffix pattern
_CURRENCY_PREFIX_RE = re.compile(r"^\s*[$€£¥₹]\s*")
_FOOTNOTE_SUFFIX_RE = re.compile(r"\s*\[[^\]]*\].*$|\s*[†‡§¶]\s*.*$")
# unit -> (family, factor to the family's base unit)
_UNIT_FACTORS = {
    "kg": ("kg", 1.0), "g": ("kg", 0.001), "lb": ("kg", 0.45359237), "lbs": ("kg", 0.45359237),
    "mb": ("GB", 1 / 1024), "gb": ("GB", 1.0), "tb": ("GB", 1024.0),
}
_MAX_UNPARSEABLE_FRACTION = 0.15  # raised to 15% to tolerate footnotes / stray text values


def _preprocess_value(v: str) -> str:
    """Strip currency prefixes ($ € £ ¥ ₹), footnote references ([1] [a] †) and thousands commas."""
    v = _CURRENCY_PREFIX_RE.sub("", v)
    v = _FOOTNOTE_SUFFIX_RE.sub("", v)
    v = v.replace(",", "")
    return v.strip()


def _extract_number(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """'8GB' -> 8, '$780,000,000' -> 780000000, '1.37kg' -> 1.37.

    Pre-processing strips leading currency symbols ($ € £ ¥ ₹), trailing
    footnote references ([1], [a], †) and thousands commas before matching.
    Known units (kg/g/lb, MB/GB/TB) are normalised to a base unit per column;
    unknown units keep the numeric part as-is.

    Refuses (and leaves the column untouched) when more than 15% of values
    still cannot be parsed after pre-processing.
    """
    col = action.column
    s = df[col]
    present = s.notna()
    cleaned = s[present].astype(str).map(_preprocess_value)
    parsed = cleaned.str.extract(_UNIT_RE)
    ok = parsed[0].notna()

    # For values that matched no unit (pure numbers after stripping), try bare numeric parse
    no_unit = ~ok
    bare_numeric = pd.to_numeric(cleaned[no_unit], errors="coerce")
    bare_ok = bare_numeric.notna()

    bad = int((~ok & ~bare_ok).sum())
    if present.sum() and bad / present.sum() > _MAX_UNPARSEABLE_FRACTION:
        raise ValueError(
            f"{bad} of {int(present.sum())} values in '{col}' are not parseable numbers "
            "after stripping currency/footnotes; extract_number refused to avoid losing information"
        )

    # Build result: unit-matched values + bare numeric values
    nums_unit = pd.to_numeric(parsed[0].str.replace(",", "", regex=False), errors="coerce")
    units = parsed[1].str.lower()
    families = {_UNIT_FACTORS[u][0] for u in units[ok].unique() if u in _UNIT_FACTORS}
    factor = units.map(lambda u: _UNIT_FACTORS[u][1] if u in _UNIT_FACTORS else 1.0)
    if len(families) > 1:
        raise ValueError(f"'{col}' mixes unit families {sorted(families)}; refused")

    result = pd.Series(np.nan, index=s.index, dtype="float64")
    result[present[present].index[ok]] = (nums_unit[ok] * factor[ok]).values
    result[present[present].index[no_unit & bare_ok]] = bare_numeric[bare_ok].values
    df[col] = result
    unit_label = next(iter(families)) if families else ("currency/number" if int(ok.sum()) == 0 else ",".join(sorted(units[ok].unique())))
    return df, ExecutionLog(unit=unit_label, values_converted=int(ok.sum()) + int(bare_ok.sum()), unparseable_set_to_missing=bad)


_COMPOSITE_RE = re.compile(r"^\s*([-+]?\d[\d,]*\.?\d*)\s*([A-Za-z]+)\s+(.+?)\s*$")


def _merge_similar_categories(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """Merge near-identical / prefix-truncated text categories (e.g. 'Machine Learnin' -> 'Machine Learning').

    Never merges values whose numeric tokens/dimensions differ (e.g. '2880x1800' vs '2560x1600'
    or 'GTX 1050' vs 'GTX 1060') or edition suffixes (e.g. 'Windows 10' vs 'Windows 10 S').
    """
    col = action.column
    threshold = action.similarity_threshold if action.similarity_threshold is not None else 0.85
    s = df[col]
    before = s.astype(str)
    counts = s.dropna().astype(str).value_counts()
    if len(counts) == 0:
        return df, ExecutionLog(values_changed=0, categories_merged=0, threshold=threshold)

    if is_spec_category_column(counts.index):
        return df, ExecutionLog(
            values_changed=0,
            categories_merged=0,
            threshold=threshold,
            note="skipped: column predominantly contains numeric specs/identifiers",
        )

    # Order candidates by descending frequency, then longer label first so full labels beat truncations on ties
    candidates = sorted(counts.index.tolist(), key=lambda v: (counts[v], len(v)), reverse=True)
    canonical_list: list[str] = []
    mapping: dict[str, str] = {}

    for val in candidates:
        low = val.strip().lower()
        matched_target = None
        for canon in canonical_list:
            if low == canon.strip().lower() or are_similar_categories(val, canon, threshold):
                matched_target = canon
                break
        if matched_target is not None:
            if val != matched_target:
                mapping[val] = matched_target
        else:
            canonical_list.append(val)

    if mapping:
        df[col] = s.map(lambda v: mapping.get(v, v) if isinstance(v, str) else v)

    changed = int(((before != df[col].astype(str)) & df[col].notna()).sum())
    return df, ExecutionLog(values_changed=changed, categories_merged=len(mapping), threshold=threshold)


def _split_composite_value(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    """Split '<number><unit> <descriptor>' (incl. multi-drive '+' like '128GB SSD +  1TB HDD')
    into '<col>_value' (total normalized float, e.g. 1152.0 GB) and '<col>_type' (e.g. 'SSD + HDD').
    """
    col = action.column
    s = df[col]
    present = s.notna()

    parsed_rows: dict[Any, tuple[float, str, set[str]]] = {}
    families_seen: set[str] = set()
    units_seen: set[str] = set()

    for idx_val, raw in s[present].items():
        parts = [p.strip() for p in str(raw).split("+") if p.strip()]
        total_val = 0.0
        types: list[str] = []
        row_units: set[str] = set()
        valid = bool(parts)

        for part in parts:
            m = _COMPOSITE_RE.match(part)
            if not m:
                valid = False
                break
            num = float(m.group(1).replace(",", ""))
            unit = m.group(2).lower()
            desc = re.sub(r"\s+", " ", m.group(3).strip())
            if unit in _UNIT_FACTORS:
                fam, factor = _UNIT_FACTORS[unit]
                families_seen.add(fam)
                total_val += num * factor
            else:
                units_seen.add(unit)
                total_val += num
            row_units.add(unit)
            if desc:
                types.append(desc)

        if valid:
            parsed_rows[idx_val] = (round(total_val, 4), " + ".join(types), row_units)

    if len(families_seen) > 1:
        raise ValueError(f"'{col}' mixes unit families {sorted(families_seen)}; refused")

    present_count = int(present.sum())
    if not present_count or (len(parsed_rows) / present_count) < 0.5:
        raise ValueError(f"column '{col}' does not match '<number><unit> <descriptor>' pattern")

    val_col = f"{col}_value"
    type_col = f"{col}_type"
    val_series = pd.Series(np.nan, index=s.index, dtype="float64")
    type_series = pd.Series(pd.NA, index=s.index, dtype="string")
    for idx_val, (t_val, t_desc, _) in parsed_rows.items():
        val_series.at[idx_val] = t_val
        type_series.at[idx_val] = t_desc

    df[val_col] = val_series
    df[type_col] = type_series
    unit_label = next(iter(families_seen)) if families_seen else ",".join(sorted(units_seen))
    return df, ExecutionLog(
        output_columns=[val_col, type_col],
        unit=unit_label,
        values_split=len(parsed_rows),
    )


def _no_action(df: pd.DataFrame, action: CleaningAction) -> tuple[pd.DataFrame, ExecutionLog]:
    return df, ExecutionLog(note="no action taken")


_ACTION_DISPATCH = {
    "drop_duplicates": _drop_duplicates,
    "drop_empty_rows": _drop_empty_rows,
    "drop_sparse_rows": _drop_sparse_rows,
    "drop_near_duplicate_rows": _drop_near_duplicate_rows,
    "drop_outlier_rows": _drop_outlier_rows,
    "drop_rows_if_missing": _drop_rows_if_missing,
    "impute_mean": _impute_mean,
    "impute_median": _impute_median,
    "impute_mode": _impute_mode,
    "impute_constant": _impute_constant,
    "clip_outliers": _clip_outliers,
    "flag_outliers": _flag_outliers,
    "drop_column": _drop_column,
    "strip_whitespace": _strip_whitespace,
    "normalize_casing": _normalize_casing,
    "merge_similar_categories": _merge_similar_categories,
    "standardize_date_format": _standardize_date_format,
    "fix_dtype": _fix_dtype,
    "extract_number": _extract_number,
    "split_composite_value": _split_composite_value,
    "no_action": _no_action,
}


# Row-wise actions run first, in this order, and always on the data as it arrived:
# blank rows must go before imputation (otherwise imputing "fills" them into fake
# rows), and outlier rows must be judged before clip_outliers flattens them.
_ROW_ACTION_ORDER = [
    "drop_empty_rows",
    "drop_sparse_rows",
    "drop_duplicates",
    "drop_near_duplicate_rows",
    "drop_outlier_rows",
]


_COLUMN_STAGE_ORDER = {
    "strip_whitespace": 0,
    "normalize_casing": 1,
    "merge_similar_categories": 1,
    "standardize_date_format": 2,
    "extract_number": 2,
    "fix_dtype": 3,
    "impute_mean": 4,
    "impute_median": 4,
    "impute_mode": 4,
    "impute_constant": 4,
    "clip_outliers": 5,
    "flag_outliers": 5,
    "split_composite_value": 5,
    "drop_rows_if_missing": 6,
    "no_action": 6,
    "drop_column": 7,
}

_NORMALIZATION_ACTIONS = {
    "strip_whitespace",
    "normalize_casing",
    "merge_similar_categories",
    "standardize_date_format",
    "extract_number",
    "fix_dtype",
}


def _order_actions(actions: list[CleaningAction]) -> list[CleaningAction]:
    """Stable sort: row-wise actions first, then canonical per-column stages, drop_column last."""
    n = len(_ROW_ACTION_ORDER)

    def key(a: CleaningAction) -> int:
        if a.action in _ROW_ACTION_ORDER:
            return _ROW_ACTION_ORDER.index(a.action)
        return n + _COLUMN_STAGE_ORDER.get(a.action, 6)
    return sorted(actions, key=key)


def execute_plan(df: pd.DataFrame, actions: list[CleaningAction]) -> tuple[pd.DataFrame, list[dict]]:
    """Apply each validated action in sequence. Returns (cleaned_df, execution_log).

    If deduplication was planned alongside normalization steps (e.g. strip_whitespace,
    normalize_casing, fix_dtype), automatically re-checks for newly exposed duplicates
    before drop_column runs. A failure in one action is caught and logged, not fatal.
    """
    execution_log = []
    ordered = _order_actions(actions)
    has_dedup = any(a.action in ("drop_duplicates", "drop_near_duplicate_rows") for a in ordered)
    normalized_applied = False
    post_dedup_done = False

    def _run_post_dedup(cur_df: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
        dup_mask = ra.find_duplicate_rows(cur_df)
        if dup_mask.any():
            next_df, detail = _drop_rows_by_mask(cur_df, dup_mask)
            execution_log.append({
                "column": "*",
                "action": "drop_duplicates",
                "reason": "re-deduplication after text/type normalization",
                "status": "applied",
                "detail": dict(detail),
            })
            return next_df, True
        return cur_df, False

    for idx_pos, action in enumerate(ordered):
        # Run post-normalization deduplication right before dropping any columns
        if action.action == "drop_column" and has_dedup and normalized_applied and not post_dedup_done:
            df, _ = _run_post_dedup(df)
            post_dedup_done = True

        handler = _ACTION_DISPATCH.get(action.action)
        if handler is None:
            execution_log.append({
                "column": action.column,
                "action": action.action,
                "reason": action.reason,
                "status": "skipped",
                "detail": {"error": "No executor implemented for this action"},
            })
            continue

        if action.action not in _ROW_ACTION_ORDER and action.column not in df.columns:
            execution_log.append({
                "column": action.column,
                "action": action.action,
                "reason": action.reason,
                "status": "skipped",
                "detail": {"error": "column no longer exists (dropped by an earlier action)"},
            })
            continue

        try:
            df, detail = handler(df, action)
            if action.action in _NORMALIZATION_ACTIONS:
                normalized_applied = True
            execution_log.append({
                "column": action.column,
                "action": action.action,
                "reason": action.reason,
                "status": "applied",
                "detail": dict(detail),
            })
            # If composite derived columns (<col>_value, <col>_type) already exist and no later
            # split_composite_value is queued for this column, recompute them so they never go out of sync.
            if (
                action.action in ("impute_mode", "impute_constant")
                and f"{action.column}_value" in df.columns
                and f"{action.column}_type" in df.columns
                and not any(
                    a.action == "split_composite_value" and a.column == action.column
                    for a in ordered[idx_pos + 1:]
                )
            ):
                df, resync_detail = _split_composite_value(
                    df,
                    CleaningAction(
                        column=action.column,
                        action="split_composite_value",
                        reason="re-derive composite columns after imputation",
                    ),
                )
                execution_log.append({
                    "column": action.column,
                    "action": "split_composite_value",
                    "reason": "re-derive composite columns after imputation",
                    "status": "applied",
                    "detail": dict(resync_detail),
                })
        except Exception as e:
            execution_log.append({
                "column": action.column,
                "action": action.action,
                "reason": action.reason,
                "status": "failed",
                "detail": {"error": str(e)},
            })

    if has_dedup and normalized_applied and not post_dedup_done:
        df, _ = _run_post_dedup(df)

    return df, execution_log
