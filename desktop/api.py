"""
desktop/api.py — Complete Python API class exposed to the React frontend via PyWebView js_api.

Every public method on AutoCleanAPI is callable from JavaScript as:
    const result = await window.pywebview.api.method_name(args)

Rules:
  - Preserves all existing autoclean backend logic (loader, profiler, row_analyzer,
    issue_detector, llm_engine, validator, fallback, executor, report, pipeline).
  - Never exposes Groq API keys to JavaScript.
  - Runs long-running tasks (LLM planning, dataset execution) in background threads
    with non-blocking task status polling.
  - Converts all Pandas/NumPy objects (including NaN, Inf, Timestamps) to clean JSON primitives.
  - Maintains persistent cleaning history in .autoclean_history.json.
"""

from __future__ import annotations

import base64
import datetime
import io
import json
import logging
import math
import platform
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Existing autoclean backend imports
from autoclean.loader import load_data, save_data, _detect_encoding
from autoclean.placeholders import normalize_placeholders
from autoclean.profiler import profile_dataframe
from autoclean.row_analyzer import analyze_rows
from autoclean.issue_detector import detect_issues
from autoclean.llm_engine import get_cleaning_plan, repair_rejected_actions
from autoclean.validator import validate_plan
from autoclean.fallback import build_fallback_plan
from autoclean.executor import execute_plan
from autoclean.postcheck import check_cleaned
from autoclean.report import generate_report
import config

log = logging.getLogger("autoclean.api")
HISTORY_FILE = config.USER_DATA_DIR / "history.json"
RUNS_DIR = config.USER_DATA_DIR / "runs"

# Auto-migrate legacy history file from working directory if present
_legacy_hist = Path.cwd() / ".autoclean_history.json"
if _legacy_hist.exists() and not HISTORY_FILE.exists():
    try:
        HISTORY_FILE.write_text(_legacy_hist.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:
        pass


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively clean data structures so they serialize to valid JSON without NaN/Inf/Timestamp errors."""
    if obj is None:
        return None
    if isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return float(obj)
    if isinstance(obj, (pd.Timestamp, datetime.datetime, datetime.date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, pd.Series, np.ndarray)):
        return [_sanitize_for_json(v) for v in obj]
    if pd.isna(obj):
        return None
    return str(obj)


class DatasetSession:
    """Holds the active in-memory dataset, analysis, recommendations, and execution artifacts."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.file_path: str | None = None
        self.file_name: str | None = None
        self.file_size_kb: float = 0.0
        self.file_format: str | None = None
        self.original_df: pd.DataFrame | None = None
        self.normalized_df: pd.DataFrame | None = None
        self.placeholder_counts: dict | None = None
        self.profile: dict | None = None
        self.row_analysis: dict | None = None
        self.annotated_profile: dict | None = None
        self.recommendations: list[dict] = []  # list of action dicts with unique id & approved status
        self.cleaned_df: pd.DataFrame | None = None
        self.execution_log: list[dict] = []
        self.rejected_actions: list[dict] = []
        self.removed_rows: pd.DataFrame | None = None
        self.post_check: dict | None = None
        self.report_markdown: str | None = None
        self.plan_source: str = "llm"
        self.llm_error: str | None = None


class AutoCleanAPI:
    """
    JavaScript-to-Python bridge for the AutoClean desktop application.
    Exposed to the frontend as window.pywebview.api.
    """

    _window = None  # Injected by app.py after window creation

    def __init__(self) -> None:
        self.session = DatasetSession()
        self._tasks: dict[str, dict] = {}
        self._ensure_history_file()

    def _ensure_history_file(self) -> None:
        if not HISTORY_FILE.exists():
            try:
                HISTORY_FILE.write_text(json.dumps([]), encoding="utf-8")
            except Exception as e:
                log.warning("Could not initialize history file: %s", e)

    # ------------------------------------------------------------------
    # 1. System & Connectivity Check
    # ------------------------------------------------------------------

    def ping(self) -> dict:
        log.info("ping() called from JavaScript")
        return {
            "message": "pong",
            "app": "AutoClean Desktop",
            "version": "0.1.0",
            "python": sys.version,
            "platform": platform.platform(),
            "arch": platform.machine(),
        }

    def get_app_info(self) -> dict:
        return {
            "name": "AutoClean Desktop",
            "version": "0.1.0",
            "description": "AI-powered automated data cleaning for CSV, XLSX, and JSON datasets.",
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "platform": platform.system(),
            "platform_release": platform.release(),
            "cwd": str(Path.cwd()),
        }

    def echo(self, payload: object) -> dict:
        return {
            "payload": payload,
            "echoed_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "source": "AutoCleanAPI.echo",
        }

    def get_settings(self) -> dict:
        """Returns safe settings without exposing sensitive raw API keys."""
        has_key = bool(config.GROQ_API_KEY)
        masked_key = ""
        if has_key:
            masked_key = f"{config.GROQ_API_KEY[:4]}...{config.GROQ_API_KEY[-4:]}" if len(config.GROQ_API_KEY) > 8 else "sk-****"

        user_cfg = config.load_user_settings()
        return {
            "status": "ok",
            "groq_model": config.GROQ_MODEL,
            "llm_temperature": config.LLM_TEMPERATURE,
            "llm_max_retries": config.LLM_MAX_RETRIES,
            "send_sample_values": config.SEND_SAMPLE_VALUES,
            "max_prompt_chars": config.MAX_PROMPT_CHARS,
            "fallback_on_llm_failure": config.FALLBACK_ON_LLM_FAILURE,
            "has_groq_api_key": has_key,
            "masked_api_key": masked_key,
            "user_data_dir": str(config.USER_DATA_DIR),
            "theme": user_cfg.get("theme", "dark"),
            "accent_color": user_cfg.get("accent_color", "purple"),
            "max_preview_rows": int(user_cfg.get("max_preview_rows", 10)),
            "auto_save_outputs": bool(user_cfg.get("auto_save_outputs", False)),
            "confidence_threshold": float(user_cfg.get("confidence_threshold", 0.75)),
            "csv_encoding": user_cfg.get("csv_encoding", "UTF-8"),
            "csv_delimiter": user_cfg.get("csv_delimiter", "comma"),
            "csv_has_header": user_cfg.get("csv_has_header", True),
            "csv_skip_empty": user_cfg.get("csv_skip_empty", True),
        }

    def save_settings(self, settings: dict) -> dict:
        """
        Saves user-configured settings (API key, model, hyperparams) to
        the local user-data directory and immediately applies them.
        """
        log.info("save_settings called")
        if not isinstance(settings, dict):
            return {"status": "error", "message": "Settings must be an object."}

        try:
            for k, v in settings.items():
                if v is not None:
                    config.update_setting(k, v)
            return {
                "status": "success",
                "message": "Settings saved successfully to local user profile.",
                "settings": self.get_settings(),
            }
        except Exception as e:
            log.error("Failed to save settings: %s", e)
            return {"status": "error", "message": str(e)}

    # ------------------------------------------------------------------
    # 2. Native File Picker Dialogs
    # ------------------------------------------------------------------

    def open_file_dialog(self) -> dict:
        """Opens native file picker for dataset files (CSV, XLSX, XLS, JSON)."""
        log.info("open_file_dialog() called")
        if self._window is None:
            raise RuntimeError("Window reference not set.")

        file_types = (
            "Supported Datasets (*.csv;*.xlsx;*.xls;*.json)",
            "CSV files (*.csv)",
            "Excel files (*.xlsx;*.xls)",
            "JSON files (*.json)",
            "All files (*.*)",
        )
        try:
            import webview
            result = self._window.create_file_dialog(
                dialog_type=webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=file_types,
            )
        except Exception as e:
            log.error("File dialog failed: %s", e)
            raise RuntimeError(f"Failed to open native file dialog: {e}")

        if not result:
            return {}

        path = Path(result[0])
        return {
            "path": str(path.resolve()),
            "name": path.name,
            "stem": path.stem,
            "suffix": path.suffix.lower().lstrip("."),
            "size_bytes": path.stat().st_size,
            "size_kb": round(path.stat().st_size / 1024, 2),
        }

    def save_file_dialog(self, default_name: str = "cleaned_dataset.csv", file_type: str = "csv") -> str | None:
        """Opens native save file dialog to pick an export destination."""
        log.info("save_file_dialog() called for %s", default_name)
        if self._window is None:
            raise RuntimeError("Window reference not set.")

        ext = file_type.lower().lstrip(".")
        if ext == "xlsx":
            filters = ("Excel Workbook (*.xlsx)", "All files (*.*)")
        elif ext == "json":
            filters = ("JSON file (*.json)", "All files (*.*)")
        elif ext == "md":
            filters = ("Markdown Report (*.md)", "All files (*.*)")
        else:
            filters = ("CSV file (*.csv)", "All files (*.*)")

        try:
            import webview
            result = self._window.create_file_dialog(
                dialog_type=webview.SAVE_DIALOG,
                save_filename=default_name,
                file_types=filters,
            )
            if result:
                return str(Path(result if isinstance(result, str) else result[0]).resolve())
        except Exception as e:
            log.error("Save file dialog error: %s", e)
        return None

    # ------------------------------------------------------------------
    # 3. Dataset Loading & Previews
    # ------------------------------------------------------------------

    @staticmethod
    def _load_csv_with_settings(path: Path) -> pd.DataFrame:
        """Load a CSV using saved File Defaults (delimiter, encoding, header, skip_empty)."""
        user_cfg = config.load_user_settings()
        delim_name = user_cfg.get("csv_delimiter", "comma")
        has_header = bool(user_cfg.get("csv_has_header", True))
        skip_empty = bool(user_cfg.get("csv_skip_empty", True))
        pref_enc = user_cfg.get("csv_encoding", "UTF-8")

        delim_map = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}
        sep = delim_map.get(delim_name, ",")

        # Preserve default auto-sniffing when using default settings
        # But still check if auto-loading failed due to mixed/non-comma delimiters
        if delim_name == "comma" and has_header and skip_empty:
            auto_df = load_data(str(path))
            
            # Detect if auto_df failed: either only 1 column, or columns 1+ are almost entirely null
            # while column 0 contains embedded delimiters like '|', ';', or '\t'
            is_single_col = len(auto_df.columns) == 1
            other_mostly_null = (
                len(auto_df.columns) > 1 and
                bool(auto_df.iloc[:10, 1:].isna().mean().mean() > 0.6)
            )
            col0_str = auto_df.iloc[:10, 0].astype(str)
            has_embedded_sep = bool(
                (col0_str.str.contains(r"\|").mean() > 0.4) or
                (col0_str.str.contains(r";").mean() > 0.4) or
                (col0_str.str.contains(r"\t").mean() > 0.4)
            )

            if is_single_col or (other_mostly_null and has_embedded_sep):
                try:
                    sample_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                    data_lines = [l for l in sample_lines[1:] if l.strip()][:10]
                    detected_sep = None
                    for candidate in ("|", ";", "\t"):
                        if data_lines and sum(candidate in ln for ln in data_lines) >= len(data_lines) * 0.5:
                            detected_sep = candidate
                            break
                    if detected_sep:
                        header_line = sample_lines[0].strip() if sample_lines else ""
                        headers = [h.strip() for h in header_line.split(",")] if "," in header_line else None
                        # If data lines have trailing commas from mixed-delimiter files, strip them
                        body_lines = [
                            re.sub(r",+\s*$", "", ln) if detected_sep in ln else ln
                            for ln in sample_lines[1:]
                        ]
                        return pd.read_csv(
                            io.StringIO("\n".join(body_lines)),
                            sep=detected_sep,
                            header=None,
                            names=headers,
                            skip_blank_lines=True,
                            on_bad_lines="skip",
                        )
                except Exception as ex:
                    log.warning("Delimiter auto-detection re-parse failed: %s", ex)
            return auto_df

        guessed = _detect_encoding(path)
        candidates = []
        for enc in (pref_enc, "utf-8-sig", guessed, "cp1252", "latin-1"):
            if enc and enc.lower() not in [c.lower() for c in candidates]:
                candidates.append(enc)

        header_arg = 0 if has_header else None
        last_error: Exception | None = None
        for enc in candidates:
            try:
                text = path.read_text(encoding=enc)
                lines = text.splitlines()
                if skip_empty:
                    lines = [ln for ln in lines if ln.strip()]
                if not lines:
                    raise ValueError("Loaded file contains no data.")

                # Handle mixed-delimiter files (e.g. comma-separated header, pipe-separated rows)
                if has_header and sep not in lines[0] and "," in lines[0]:
                    headers = [h.strip() for h in lines[0].split(",")]
                    body = "\n".join(lines[1:])
                    return pd.read_csv(
                        io.StringIO(body),
                        sep=sep,
                        header=None,
                        names=headers,
                        skip_blank_lines=skip_empty,
                        on_bad_lines="warn",
                    )

                return pd.read_csv(
                    path,
                    sep=sep,
                    encoding=enc,
                    header=header_arg,
                    skip_blank_lines=skip_empty,
                    on_bad_lines="warn",
                )
            except (UnicodeDecodeError, UnicodeError) as e:
                last_error = e
        raise ValueError(f"Could not decode CSV with any supported encoding: {last_error}")

    def load_dataset(self, file_path: str) -> dict:
        """
        Loads dataset using autoclean.loader.load_data (or saved CSV parser defaults).
        Computes basic metadata, normalizes placeholders, and returns summary info.
        """
        log.info("load_dataset() called for: %s", file_path)
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        try:
            if path.suffix.lower() == ".csv":
                df = self._load_csv_with_settings(path)
            else:
                df = load_data(str(path))
            normalized_df, placeholder_counts = normalize_placeholders(df)

            self.session.reset()
            self.session.file_path = str(path.resolve())
            self.session.file_name = path.name
            self.session.file_format = path.suffix.lower().lstrip(".")
            self.session.file_size_kb = round(path.stat().st_size / 1024, 2)
            self.session.original_df = df
            self.session.normalized_df = normalized_df
            self.session.placeholder_counts = placeholder_counts

            columns = [str(c) for c in df.columns]
            user_cfg = config.load_user_settings()
            preview_limit = max(5, min(int(user_cfg.get("max_preview_rows", 10)), 200))
            sample_preview = self.get_dataset_preview(offset=0, limit=preview_limit)

            return {
                "status": "success",
                "file_name": self.session.file_name,
                "file_path": self.session.file_path,
                "file_format": self.session.file_format,
                "file_size_kb": self.session.file_size_kb,
                "row_count": len(df),
                "column_count": len(columns),
                "columns": columns,
                "preview": sample_preview.get("rows", []),
            }
        except Exception as e:
            log.error("Failed to load dataset: %s", e, exc_info=True)
            return {"status": "error", "error": str(e)}

    def load_dataset_upload(self, file_name: str, content_b64: str) -> dict:
        """
        Loads a dataset dropped or selected via HTML5 file API (where File.path
        may be unavailable in WebView2) by decoding base64 content to a local file.
        """
        safe_name = Path(file_name or "uploaded.csv").name
        uploads_dir = config.USER_DATA_DIR / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        dest = uploads_dir / safe_name
        try:
            raw_b64 = content_b64.split(",", 1)[-1]
            dest.write_bytes(base64.b64decode(raw_b64))
            return self.load_dataset(str(dest))
        except Exception as e:
            log.error("Failed to load uploaded dataset bytes: %s", e, exc_info=True)
            return {"status": "error", "error": str(e)}

    def get_dataset_preview(self, offset: int = 0, limit: int = 50, which: str = "original") -> dict:
        """Returns paginated actual rows with their individual cell values."""
        df = self.session.cleaned_df if which == "cleaned" else self.session.original_df
        if df is None:
            return {"columns": [], "rows": [], "total_rows": 0, "offset": offset, "limit": limit}

        total_rows = len(df)
        safe_offset = max(0, min(offset, total_rows))
        slice_df = df.iloc[safe_offset : safe_offset + limit]

        # Convert records into clean primitives
        records = []
        for idx, row in slice_df.iterrows():
            row_dict = {"_row_id": str(idx)}
            for col in df.columns:
                row_dict[str(col)] = _sanitize_for_json(row[col])
            records.append(row_dict)

        return {
            "columns": [str(c) for c in df.columns],
            "rows": records,
            "total_rows": total_rows,
            "offset": safe_offset,
            "limit": limit,
        }

    # ------------------------------------------------------------------
    # 4. Data Profiling & Issue Detection
    # ------------------------------------------------------------------

    def profile_dataset(self) -> dict:
        """
        Executes real data profiling and row-level issue analysis on the loaded dataset.
        Returns missing values, duplicates, outliers, types, and column statistics.
        """
        if self.session.original_df is None:
            raise ValueError("No dataset loaded. Call load_dataset() first.")

        df = self.session.normalized_df if self.session.normalized_df is not None else self.session.original_df

        # 1. Profile dataframe
        dataset_profile = profile_dataframe(df)
        self.session.profile = dataset_profile

        # 2. Row-level analysis
        row_analysis = analyze_rows(df)
        self.session.row_analysis = row_analysis

        # 3. Issue detection
        annotated = detect_issues(df, dataset_profile)
        annotated_profile = {
            "row_count": dataset_profile["row_count"],
            "column_count": dataset_profile["column_count"],
            "duplicate_row_count": dataset_profile["duplicate_row_count"],
            "dataset_issues": annotated["dataset_issues"],
            "row_analysis": row_analysis,
            "columns": annotated["columns"],
        }
        self.session.annotated_profile = annotated_profile

        # Build column stats list
        cols_summary = []
        for col_data in annotated_profile["columns"]:
            num_stats = col_data.get("numeric_stats") or {}
            cols_summary.append({
                "name": col_data["column"],
                "dtype": col_data["dtype"],
                "missing_count": col_data["missing_count"],
                "missing_pct": col_data["missing_pct"],
                "unique_count": col_data["unique_count"],
                "issues": col_data.get("issues_detected", []),
                "sample_values": col_data.get("sample_values", []),
                "is_numeric": bool(num_stats),
                "numeric_stats": {
                    "mean": num_stats.get("mean"),
                    "std": num_stats.get("std"),
                    "min": num_stats.get("min"),
                    "max": num_stats.get("max"),
                    "outlier_count": num_stats.get("outlier_count", 0),
                } if num_stats else None,
            })

        # Calculate type distribution percentages
        type_counts: dict[str, int] = {}
        for c in cols_summary:
            dt = c["dtype"].lower()
            if "int" in dt:
                cat = "Integer"
            elif "float" in dt:
                cat = "Float"
            elif "date" in dt or "time" in dt:
                cat = "Date"
            else:
                cat = "String"
            type_counts[cat] = type_counts.get(cat, 0) + 1

        total_cols = len(cols_summary) or 1
        type_distribution = [
            {"label": k, "count": f"{v} cols", "pct": round(v / total_cols * 100), "raw_count": v}
            for k, v in type_counts.items()
        ]

        # Calculate total missing cells
        total_missing_cells = sum(c["missing_count"] for c in cols_summary)
        total_cells = (dataset_profile["row_count"] * dataset_profile["column_count"]) or 1
        missing_cells_pct = round((total_missing_cells / total_cells) * 100, 2)

        return _sanitize_for_json({
            "status": "success",
            "file_name": self.session.file_name,
            "total_rows": dataset_profile["row_count"],
            "total_columns": dataset_profile["column_count"],
            "total_missing_cells": total_missing_cells,
            "missing_cells_pct": missing_cells_pct,
            "exact_duplicate_rows": row_analysis.get("exact_duplicate_rows", 0),
            "near_duplicate_rows": row_analysis.get("near_duplicate_rows_incl_exact", 0),
            "fully_empty_rows": row_analysis.get("fully_empty_rows", 0),
            "sparse_rows": row_analysis.get("sparse_rows_over_50pct_blank", 0),
            "dataset_issues": annotated_profile["dataset_issues"],
            "type_distribution": type_distribution,
            "columns": cols_summary,
            "row_analysis": row_analysis,
        })

    # ------------------------------------------------------------------
    # 5. AI Recommendations (Groq + Fallback)
    # ------------------------------------------------------------------

    def generate_recommendations(self, options: dict | None = None) -> dict:
        """
        Asynchronously generates cleaning recommendations using Groq or fallback.
        Respects UploadPage configuration flags (autoImpute, removeDuplicates,
        normalizeTypes, aiAssisted).
        Returns a task_id immediately so the UI stays responsive.
        """
        if self.session.original_df is None:
            raise ValueError("No dataset loaded.")

        opts = options if isinstance(options, dict) else {}
        allow_impute = bool(opts.get("autoImpute", True))
        allow_dedup = bool(opts.get("removeDuplicates", True))
        allow_normalize = bool(opts.get("normalizeTypes", True))
        use_ai = bool(opts.get("aiAssisted", True))

        task_id = str(uuid.uuid4())
        self._tasks[task_id] = {"status": "running", "progress": 10, "result": None, "error": None}

        def worker() -> None:
            try:
                # Ensure profiled first
                if self.session.annotated_profile is None:
                    self.profile_dataset()

                annotated = self.session.annotated_profile
                self._tasks[task_id]["progress"] = 30
                known_cols = list(self.session.original_df.columns)

                if not use_ai:
                    fallback_plan = build_fallback_plan(annotated)
                    validation_result = validate_plan(fallback_plan, known_cols)
                    plan_source = "fallback"
                    llm_error = None
                else:
                    # Privacy check: omit sample values if configured
                    llm_input_profile = dict(annotated)
                    if not config.SEND_SAMPLE_VALUES:
                        llm_input_profile["columns"] = [
                            {k: v for k, v in c.items() if k != "sample_values"}
                            for c in llm_input_profile["columns"]
                        ]

                    raw_plan = get_cleaning_plan(llm_input_profile)
                    llm_error = raw_plan.get("error") if isinstance(raw_plan, dict) else "Non-JSON response"
                    self._tasks[task_id]["progress"] = 65

                    validation_result = validate_plan(raw_plan, known_cols)
                    plan_source = "llm"

                    # Repair pass if rejected actions exist (pruning repaired items from rejected list)
                    if validation_result.rejected and not llm_error:
                        repair = repair_rejected_actions(llm_input_profile, validation_result.rejected)
                        if repair.get("actions"):
                            fixed = validate_plan(repair, known_cols)
                            still_rejected = list(validation_result.rejected)
                            for new in fixed.valid_actions:
                                for i, r in enumerate(still_rejected):
                                    raw = r.get("raw")
                                    if isinstance(raw, dict) and raw.get("action") == new.action:
                                        del still_rejected[i]
                                        break
                            validation_result.valid_actions.extend(fixed.valid_actions)
                            validation_result.rejected = still_rejected + fixed.rejected
                            if fixed.valid_actions:
                                plan_source = "llm+repair"

                    # Fallback to rule-based plan if LLM failed
                    if config.FALLBACK_ON_LLM_FAILURE and (llm_error or not validation_result.valid_actions):
                        fallback_plan = build_fallback_plan(annotated)
                        validation_result = validate_plan(fallback_plan, known_cols)
                        plan_source = "fallback"

                # Apply UploadPage cleaning configuration filters
                impute_actions = {"impute_mean", "impute_median", "impute_mode", "impute_constant"}
                dedup_actions = {"drop_duplicates", "drop_near_duplicate_rows"}
                normalize_actions = {"fix_dtype", "standardize_date_format", "extract_number", "normalize_casing"}

                filtered_actions = []
                for act in validation_result.valid_actions:
                    if not allow_impute and act.action in impute_actions:
                        continue
                    if not allow_dedup and act.action in dedup_actions:
                        continue
                    if not allow_normalize and act.action in normalize_actions:
                        continue
                    filtered_actions.append(act)
                validation_result.valid_actions = filtered_actions

                self.session.plan_source = plan_source
                self.session.llm_error = llm_error
                # Persist rejected actions for diagnostics / UI display
                self.session.rejected_actions = [
                    {"raw": r.get("raw"), "error": str(r.get("error", ""))}
                    for r in (validation_result.rejected or [])
                ]

                user_cfg = config.load_user_settings()
                confidence_threshold = float(user_cfg.get("confidence_threshold", 0.75))

                # Transform valid actions into structured recommendation items
                recs = []
                for idx, act in enumerate(validation_result.valid_actions):
                    rec_id = f"act_{idx + 1}"
                    col = act.column
                    act_type = act.action

                    # Determine estimated affected rows
                    affected_rows = 0
                    if col == "*" or act_type.startswith("drop_"):
                        if act_type == "drop_empty_rows":
                            affected_rows = self.session.row_analysis.get("fully_empty_rows", 0) if self.session.row_analysis else 0
                        elif act_type in ("drop_duplicates", "drop_near_duplicate_rows"):
                            affected_rows = self.session.row_analysis.get("exact_duplicate_rows", 0) if self.session.row_analysis else 0
                        elif act_type == "drop_sparse_rows":
                            affected_rows = self.session.row_analysis.get("sparse_rows_over_50pct_blank", 0) if self.session.row_analysis else 0
                        else:
                            affected_rows = len(self.session.original_df)
                    else:
                        col_item = next((c for c in self.session.profile["columns"] if c["column"] == col), None) if self.session.profile else None
                        if col_item:
                            if "impute" in act_type:
                                affected_rows = col_item.get("missing_count", 0)
                            elif act_type == "clip_outliers":
                                affected_rows = (col_item.get("numeric_stats") or {}).get("outlier_count", 0)
                            else:
                                affected_rows = len(self.session.original_df)

                    # Determine priority
                    priority = "medium"
                    if act_type in ("drop_empty_rows", "drop_duplicates", "fix_dtype") or affected_rows > 100:
                        priority = "high"
                    elif act_type in ("strip_whitespace", "no_action"):
                        priority = "low"

                    rec_item = {
                        "id": rec_id,
                        "action": act.action,
                        "column": act.column,
                        "reason": act.reason,
                        "priority": priority,
                        "affected_rows": affected_rows,
                        "confidence": 95 if plan_source == "llm" else 88,
                        "approved": False,  # require explicit user approval before execution
                        "parameters": {
                            "target_format": act.target_format,
                            "target_dtype": act.target_dtype,
                            "method": act.method,
                            "multiplier": act.multiplier,
                            "casing": act.casing,
                            "fill_value": act.fill_value,
                            "threshold": act.threshold,
                            "min_outlier_cols": act.min_outlier_cols,
                        },
                        "action_model": act,
                    }
                    recs.append(rec_item)

                self.session.recommendations = recs
                self._tasks[task_id]["progress"] = 100
                self._tasks[task_id]["status"] = "completed"
                self._tasks[task_id]["result"] = _sanitize_for_json({
                    "plan_source": plan_source,
                    "llm_error": llm_error,
                    "confidence_threshold": confidence_threshold,
                    "recommendations": [
                        {k: v for k, v in r.items() if k != "action_model"}
                        for r in recs
                    ],
                })
            except Exception as e:
                log.error("Worker failed in generate_recommendations: %s", e, exc_info=True)
                self._tasks[task_id]["status"] = "failed"
                self._tasks[task_id]["error"] = str(e)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return {"task_id": task_id, "status": "started"}

    def get_task_status(self, task_id: str) -> dict:
        """Polls status of asynchronous background tasks."""
        task = self._tasks.get(task_id)
        if not task:
            return {"status": "not_found", "error": "Invalid task ID"}
        return task

    def update_action_status(self, action_id: str, approved: bool) -> dict:
        """Toggles approval/rejection for an individual recommendation action."""
        for r in self.session.recommendations:
            if r["id"] == action_id:
                r["approved"] = approved
                return {"status": "success", "id": action_id, "approved": approved}
        return {"status": "error", "message": f"Action ID '{action_id}' not found"}

    # ------------------------------------------------------------------
    # 6. Cleaning Execution & Diffs
    # ------------------------------------------------------------------

    def execute_cleaning(self, selected_action_ids: list[str] | None = None) -> dict:
        """
        Executes approved cleaning actions in a background thread.
        Generates before/after slices, collects removed rows, and generates markdown report.
        """
        if self.session.original_df is None:
            raise ValueError("No dataset loaded.")

        task_id = str(uuid.uuid4())
        self._tasks[task_id] = {"status": "running", "progress": 10, "result": None, "error": None}

        def worker() -> None:
            try:
                # 1. Determine actions to execute
                actions_to_execute = []
                for rec in self.session.recommendations:
                    is_selected = (
                        (selected_action_ids is None and rec.get("approved", False))
                        or (selected_action_ids is not None and rec["id"] in selected_action_ids)
                    )
                    if is_selected and "action_model" in rec:
                        actions_to_execute.append(rec["action_model"])

                self._tasks[task_id]["progress"] = 30

                # 2. Execute plan
                df_to_clean = self.session.normalized_df.copy() if self.session.normalized_df is not None else self.session.original_df.copy()
                cleaned_df, execution_log = execute_plan(df_to_clean, actions_to_execute)

                self._tasks[task_id]["progress"] = 65

                # 3. Collect removed rows
                from autoclean.pipeline import _collect_removed_rows
                removed_rows = _collect_removed_rows(self.session.original_df, execution_log)
                post_check = check_cleaned(cleaned_df)

                # 4. Generate report
                report_markdown = generate_report(
                    original_df=self.session.original_df,
                    cleaned_df=cleaned_df,
                    execution_log=execution_log,
                    rejected_actions=self.session.rejected_actions,
                    llm_error=self.session.llm_error,
                    row_analysis=self.session.row_analysis,
                    removed_rows=removed_rows,
                    placeholder_counts=self.session.placeholder_counts,
                    post_check=post_check,
                    plan_source=self.session.plan_source,
                )

                self.session.cleaned_df = cleaned_df
                self.session.execution_log = execution_log
                self.session.removed_rows = removed_rows
                self.session.post_check = post_check
                self.session.report_markdown = report_markdown

                results_payload = self.get_cleaning_results()
                user_cfg = config.load_user_settings()
                if user_cfg.get("auto_save_outputs", False) and self.session.file_path:
                    try:
                        src_path = Path(self.session.file_path)
                        uploads_root = config.USER_DATA_DIR / "uploads"
                        if uploads_root in src_path.parents:
                            exports_dir = config.USER_DATA_DIR / "exports"
                            exports_dir.mkdir(parents=True, exist_ok=True)
                            auto_dest = exports_dir / f"{src_path.stem}_cleaned.csv"
                        else:
                            auto_dest = src_path.with_name(f"{src_path.stem}_cleaned.csv")
                        save_data(cleaned_df, str(auto_dest))
                        results_payload["auto_saved_path"] = str(auto_dest.resolve())
                    except Exception as save_err:
                        log.warning("Auto-save cleaned output failed: %s", save_err)

                run_id = uuid.uuid4().hex[:12]
                archive_info = self._archive_run_artifacts(
                    run_id=run_id,
                    cleaned_df=cleaned_df,
                    removed_rows=removed_rows,
                    report_markdown=report_markdown,
                    results_payload=results_payload,
                )

                # 5. Persist run to local history
                self._append_to_history(
                    run_id=run_id,
                    file_name=self.session.file_name or "dataset",
                    original_rows=len(self.session.original_df),
                    cleaned_rows=len(cleaned_df),
                    issues_resolved=len([e for e in execution_log if e.get("status") == "applied"]),
                    removed_rows_count=len(removed_rows),
                    report_markdown=report_markdown,
                    archive_info=archive_info,
                )

                self._tasks[task_id]["progress"] = 100
                self._tasks[task_id]["status"] = "completed"
                self._tasks[task_id]["result"] = results_payload
            except Exception as e:
                log.error("Cleaning execution failed: %s", e, exc_info=True)
                self._tasks[task_id]["status"] = "failed"
                self._tasks[task_id]["error"] = str(e)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return {"task_id": task_id, "status": "started"}

    @staticmethod
    def _column_quality_metrics(series: pd.Series) -> dict:
        """Computes total entries, non-null entries, null count, and inconsistent value count for one column."""
        from autoclean.placeholders import PLACEHOLDER_TOKENS
        from autoclean.issue_detector import _DATE_PATTERNS, _detect_date_format_inconsistency

        total_entries = int(len(series))
        null_mask = series.isna()
        null_count = int(null_mask.sum())
        non_null_entries = total_entries - null_count

        inconsistent_count = 0
        if non_null_entries > 0 and (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
            present = ~null_mask
            s_str = series[present].astype(str)
            inconsistent_mask = pd.Series(False, index=s_str.index)

            # 1. Placeholder strings or empty/whitespace-only cells
            stripped_lower = s_str.str.strip().str.lower()
            inconsistent_mask |= (stripped_lower == "") | stripped_lower.isin(PLACEHOLDER_TOKENS)

            # 2. Leading / trailing whitespace
            inconsistent_mask |= s_str.map(lambda v: v != v.strip())

            # 3. Non-canonical casing variants (values differing from most common casing)
            counts = s_str.value_counts()
            canonical: dict[str, str] = {}
            for val in counts.index:
                canonical.setdefault(val.lower(), val)
            inconsistent_mask |= s_str.map(lambda v: canonical.get(v.lower(), v) != v)

            # 4. Mixed numeric/text noise (when >=50% parse as numbers but not all)
            coerced = pd.to_numeric(s_str.str.strip(), errors="coerce")
            num_ratio = float(coerced.notna().mean())
            if 0.5 <= num_ratio < 1.0:
                inconsistent_mask |= coerced.isna()

            # 5. Mixed date formats (count values not matching the dominant date pattern)
            if _detect_date_format_inconsistency(series):
                pattern_hits = {}
                matched_idx: dict[int, list[Any]] = {}
                for idx_val, val in s_str.items():
                    hit = -1
                    v_strip = val.strip()
                    for pi, pat in enumerate(_DATE_PATTERNS):
                        if pat.match(v_strip):
                            hit = pi
                            break
                    pattern_hits[hit] = pattern_hits.get(hit, 0) + 1
                    matched_idx.setdefault(hit, []).append(idx_val)
                valid_patterns = {k: v for k, v in pattern_hits.items() if k >= 0}
                if valid_patterns:
                    dominant_pat = max(valid_patterns, key=lambda k: valid_patterns[k])
                    for k, idxs in matched_idx.items():
                        if k != dominant_pat:
                            inconsistent_mask.loc[idxs] = True

            inconsistent_count = int(inconsistent_mask.sum())

        return {
            "total_entries": total_entries,
            "non_null": non_null_entries,
            "null_count": null_count,
            "inconsistent_count": inconsistent_count,
            "dtype": str(series.dtype),
        }

    def get_cleaning_results(self) -> dict:
        """Returns structured comparison of cleaning results with column-level quality metrics."""
        if self.session.original_df is None or self.session.cleaned_df is None:
            return {"status": "none", "message": "No cleaning run completed yet."}

        orig_df = self.session.original_df
        clean_df = self.session.cleaned_df
        orig_len = len(orig_df)
        clean_len = len(clean_df)
        removed_count = len(self.session.removed_rows) if self.session.removed_rows is not None else 0
        applied_entries = [e for e in self.session.execution_log if e.get("status") == "applied"]

        column_comparison = []
        total_nulls_before = 0
        total_nulls_after = 0
        total_inconsistent_before = 0
        total_inconsistent_after = 0
        columns_improved = 0

        for col in orig_df.columns:
            col_name = str(col)
            b_metrics = self._column_quality_metrics(orig_df[col])
            total_nulls_before += b_metrics["null_count"]
            total_inconsistent_before += b_metrics["inconsistent_count"]

            if col in clean_df.columns:
                a_metrics = self._column_quality_metrics(clean_df[col])
                total_nulls_after += a_metrics["null_count"]
                total_inconsistent_after += a_metrics["inconsistent_count"]

                improved = (
                    a_metrics["null_count"] < b_metrics["null_count"]
                    or a_metrics["inconsistent_count"] < b_metrics["inconsistent_count"]
                    or a_metrics["dtype"] != b_metrics["dtype"]
                    or a_metrics["non_null"] != b_metrics["non_null"]
                    or a_metrics["total_entries"] != b_metrics["total_entries"]
                )
                if improved:
                    columns_improved += 1
                status = "modified" if improved else "unchanged"
            else:
                a_metrics = None
                status = "dropped"

            column_comparison.append({
                "column": col_name,
                "status": status,
                "before": b_metrics,
                "after": a_metrics,
            })

        comparison_summary = {
            "total_columns": len(orig_df.columns),
            "columns_improved": columns_improved,
            "columns_dropped": len([c for c in column_comparison if c["status"] == "dropped"]),
            "nulls_before": total_nulls_before,
            "nulls_after": total_nulls_after,
            "inconsistent_before": total_inconsistent_before,
            "inconsistent_after": total_inconsistent_after,
            "rows_removed": removed_count,
        }

        # Keep lightweight preview metadata for compatibility
        common_cols = [str(c) for c in orig_df.columns if c in clean_df.columns]

        # Simplified change log
        change_log = []
        for entry in self.session.execution_log:
            change_log.append({
                "action": entry.get("action"),
                "column": entry.get("column"),
                "reason": entry.get("reason"),
                "status": entry.get("status"),
                "detail": {k: v for k, v in entry.get("detail", {}).items() if not str(k).startswith("_")},
            })

        return _sanitize_for_json({
            "status": "success",
            "file_name": self.session.file_name,
            "original_rows": orig_len,
            "cleaned_rows": clean_len,
            "rows_removed": removed_count,
            "issues_resolved": len(applied_entries),
            "execution_log": change_log,
            "column_comparison": column_comparison,
            "comparison_summary": comparison_summary,
            "columns": common_cols,
            "post_check": self.session.post_check,
            "report_markdown": self.session.report_markdown,
        })

    # ------------------------------------------------------------------
    # 7. Dataset Exporting & Reports
    # ------------------------------------------------------------------

    def export_dataset(
        self,
        export_type: str = "cleaned",
        target_path: str | None = None,
        run_id: str | None = None,
    ) -> dict:
        """
        Exports cleaned dataset, dropped rows, or markdown report to disk.
        When run_id is provided, exports the archived artifacts for that specific
        historical run rather than the active in-memory session.
        If target_path is not given, prompts user with native save dialog.
        """
        if run_id:
            return self._export_archived_run(run_id=str(run_id), export_type=export_type, target_path=target_path)

        if self.session.cleaned_df is None and export_type == "cleaned":
            raise ValueError("No cleaned dataset available to export.")

        stem = Path(self.session.file_path).stem if self.session.file_path else "dataset"

        if export_type == "cleaned":
            default_name = f"{stem}_cleaned.csv"
            ext = "csv"
            df_to_save = self.session.cleaned_df
        elif export_type == "removed_rows":
            default_name = f"{stem}_removed_rows.csv"
            ext = "csv"
            df_to_save = self.session.removed_rows
        elif export_type == "report":
            default_name = f"{stem}_report.md"
            ext = "md"
            df_to_save = None
        else:
            raise ValueError(f"Unknown export type: {export_type}")

        if not target_path:
            target_path = self.save_file_dialog(default_name=default_name, file_type=ext)
            if not target_path:
                return {"status": "cancelled"}

        dest = Path(target_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

        if export_type == "report":
            with open(dest, "w", encoding="utf-8") as f:
                f.write(self.session.report_markdown or "# AutoClean Report\nNo data.")
        else:
            if df_to_save is not None:
                save_data(df_to_save, str(dest))
            else:
                return {"status": "error", "message": "Nothing to save."}

        return {
            "status": "success",
            "saved_path": str(dest.resolve()),
            "file_size_kb": round(dest.stat().st_size / 1024, 2),
        }

    def _export_archived_run(
        self, run_id: str, export_type: str = "cleaned", target_path: str | None = None
    ) -> dict:
        """Exports a cleaned dataset, removed rows CSV, or report from a specific archived run."""
        history = self._read_history_records()
        record = next((r for r in history if str(r.get("run_id") or r.get("id")) == run_id), None)
        if not record:
            return {"status": "error", "message": f"History record '{run_id}' not found."}

        run_dir = RUNS_DIR / str(record.get("run_id") or run_id)
        stem = Path(record.get("name") or "dataset").stem

        artifact_map = {
            "cleaned": (run_dir / "cleaned.csv", f"{stem}_cleaned.csv", "csv"),
            "removed_rows": (run_dir / "removed_rows.csv", f"{stem}_removed_rows.csv", "csv"),
            "report": (run_dir / "report.md", f"{stem}_report.md", "md"),
        }
        if export_type not in artifact_map:
            raise ValueError(f"Unknown export type: {export_type}")

        src_file, default_name, ext = artifact_map[export_type]
        legacy_report = record.get("report_summary") if export_type == "report" else None
        if not src_file.exists() and not legacy_report:
            return {
                "status": "error",
                "message": "Archived file is not available for this older run (re-clean to archive outputs).",
            }

        if not target_path:
            target_path = self.save_file_dialog(default_name=default_name, file_type=ext)
            if not target_path:
                return {"status": "cancelled"}

        dest = Path(target_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src_file.exists():
            shutil.copy2(src_file, dest)
        else:
            dest.write_text(str(legacy_report), encoding="utf-8")
        return {
            "status": "success",
            "saved_path": str(dest.resolve()),
            "file_size_kb": round(dest.stat().st_size / 1024, 2),
        }

    # ------------------------------------------------------------------
    # 8. History Persistence & Run Archiving
    # ------------------------------------------------------------------

    @staticmethod
    def _read_history_records() -> list[dict]:
        if HISTORY_FILE.exists():
            try:
                data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []
        return []

    def _archive_run_artifacts(
        self,
        run_id: str,
        cleaned_df: pd.DataFrame,
        removed_rows: pd.DataFrame | None,
        report_markdown: str | None,
        results_payload: dict,
    ) -> dict:
        """Persists cleaned CSV, removed rows, report, and summary JSON per run."""
        run_dir = RUNS_DIR / run_id
        info = {
            "has_cleaned_file": False,
            "has_removed_rows": False,
            "has_report": False,
            "has_results": False,
            "report_size_kb": 0.0,
        }
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
            cleaned_path = run_dir / "cleaned.csv"
            save_data(cleaned_df, str(cleaned_path))
            info["has_cleaned_file"] = cleaned_path.exists()

            if removed_rows is not None and not removed_rows.empty:
                removed_path = run_dir / "removed_rows.csv"
                save_data(removed_rows, str(removed_path))
                info["has_removed_rows"] = removed_path.exists()

            report_path = run_dir / "report.md"
            report_text = report_markdown or "# AutoClean Report\nNo data."
            report_path.write_text(report_text, encoding="utf-8")
            info["has_report"] = report_path.exists()
            info["report_size_kb"] = round(max(report_path.stat().st_size / 1024, 0.1), 1)

            results_path = run_dir / "results.json"
            results_path.write_text(json.dumps(results_payload), encoding="utf-8")
            info["has_results"] = results_path.exists()
        except Exception as e:
            log.warning("Failed to archive run artifacts for %s: %s", run_id, e)
        return info

    def _append_to_history(
        self,
        run_id: str,
        file_name: str,
        original_rows: int,
        cleaned_rows: int,
        issues_resolved: int,
        removed_rows_count: int,
        report_markdown: str | None,
        archive_info: dict | None = None,
    ) -> None:
        history = self._read_history_records()
        archive = archive_info or {}
        now = datetime.datetime.now()

        record = {
            "id": run_id,
            "run_id": run_id,
            "name": file_name,
            "type": file_name.split(".")[-1].upper() if "." in file_name else "CSV",
            "original_rows": original_rows,
            "cleaned_rows": cleaned_rows,
            "issues": issues_resolved,
            "removed_rows": removed_rows_count,
            "status": "Completed",
            "date": now.strftime("%b %d, %Y %H:%M"),
            "timestamp": now.isoformat(timespec="seconds"),
            "has_cleaned_file": bool(archive.get("has_cleaned_file")),
            "has_removed_rows": bool(archive.get("has_removed_rows")),
            "has_report": bool(archive.get("has_report")),
            "has_results": bool(archive.get("has_results")),
            "report_size_kb": archive.get("report_size_kb", 0.0),
            "report_summary": (report_markdown or "")[:500],
        }
        history.insert(0, record)
        try:
            HISTORY_FILE.write_text(json.dumps(history[:50], indent=2), encoding="utf-8")
        except Exception as e:
            log.warning("Failed to write history: %s", e)

    def get_cleaning_history(self) -> dict:
        """Returns persisted cleaning history with live archive availability flags."""
        try:
            data = self._read_history_records()
            enriched = []
            for rec in data:
                item = dict(rec)
                rid = item.get("run_id")
                if rid:
                    run_dir = RUNS_DIR / str(rid)
                    item["has_cleaned_file"] = (run_dir / "cleaned.csv").exists()
                    item["has_removed_rows"] = (run_dir / "removed_rows.csv").exists()
                    has_full_report = (run_dir / "report.md").exists()
                    item["has_report"] = has_full_report or bool(item.get("report_summary"))
                    item["is_full_report"] = has_full_report
                    item["has_results"] = (run_dir / "results.json").exists()
                    if has_full_report and not item.get("report_size_kb"):
                        item["report_size_kb"] = round(
                            max((run_dir / "report.md").stat().st_size / 1024, 0.1), 1
                        )
                else:
                    item["has_cleaned_file"] = False
                    item["has_removed_rows"] = False
                    item["has_report"] = bool(item.get("report_summary"))
                    item["is_full_report"] = False
                    item["has_results"] = False
                enriched.append(item)
            return {"status": "success", "records": enriched}
        except Exception as e:
            return {"status": "error", "message": str(e), "records": []}

    def get_history_report(self, run_id: str) -> dict:
        """Returns full archived report markdown (or saved summary for older runs) for a historical run."""
        if not run_id:
            return {"status": "error", "message": "Missing run ID."}

        history = self._read_history_records()
        rec = next((r for r in history if str(r.get("run_id") or r.get("id")) == str(run_id)), None)
        if not rec:
            return {"status": "error", "message": "History record not found."}

        rid = str(rec.get("run_id") or run_id)
        report_path = RUNS_DIR / rid / "report.md"
        if report_path.exists():
            try:
                return _sanitize_for_json({
                    "status": "success",
                    "run_id": rid,
                    "file_name": rec.get("name", "dataset"),
                    "date": rec.get("date", ""),
                    "report_markdown": report_path.read_text(encoding="utf-8"),
                    "is_summary_only": False,
                })
            except Exception as e:
                return {"status": "error", "message": str(e)}

        summary = rec.get("report_summary")
        if summary:
            return _sanitize_for_json({
                "status": "success",
                "run_id": rid,
                "file_name": rec.get("name", "dataset"),
                "date": rec.get("date", ""),
                "report_markdown": summary,
                "is_summary_only": True,
            })

        return {"status": "error", "message": "No report archived for this run."}

    def get_history_result(self, run_id: str) -> dict:
        """Loads persisted cleaning results JSON for a historical run, or falls back to history metadata."""
        if not run_id:
            return {"status": "error", "message": "Missing run ID."}
        results_path = RUNS_DIR / str(run_id) / "results.json"
        if results_path.exists():
            try:
                data = json.loads(results_path.read_text(encoding="utf-8"))
                data["run_id"] = str(run_id)
                return _sanitize_for_json(data)
            except Exception as e:
                return {"status": "error", "message": str(e)}

        history = self._read_history_records()
        rec = next((r for r in history if str(r.get("run_id") or r.get("id")) == str(run_id)), None)
        if not rec:
            return {"status": "error", "message": "History record not found."}

        return _sanitize_for_json({
            "status": "success",
            "file_name": rec.get("name", "dataset"),
            "original_rows": rec.get("original_rows", 0),
            "cleaned_rows": rec.get("cleaned_rows", 0),
            "rows_removed": rec.get("removed_rows", 0),
            "issues_resolved": rec.get("issues", 0),
            "execution_log": [],
            "before_rows": [],
            "after_rows": [],
            "columns": [],
            "report_markdown": rec.get("report_summary") or "# AutoClean Report\nSummary only (older run).",
        })
