import concurrent.futures
import csv
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .constants import (
    AGE_FIELDS,
    ALLOWED_TEXT_VALUES,
    BOOL_FIELDS,
    OPTIONAL_TEXT_FIELDS,
    TEXT_FIELDS,
)
from .llm_client import LocalLLMClient


def normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def parse_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in {"true", "1", "yes", "y"}:
        return True
    if s in {"false", "0", "no", "n"}:
        return False
    return None


def parse_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)

    s = str(value).strip().replace(",", "")
    if s == "":
        return None
    if s in {"-", "na", "n/a", "none", "null", "unknown", "-100"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_age_range_from_text(text: str) -> Tuple[Optional[float], Optional[float]]:
    patterns = [
        r"\b(\d{1,3})\s*[-to]{1,3}\s*(\d{1,3})\b",
        r"between\s+(\d{1,3})\s+and\s+(\d{1,3})",
        r"age\s*(?:of)?\s*(\d{1,3})\s*(?:to|-)\s*(\d{1,3})",
    ]
    lowered = text.lower()
    for pattern in patterns:
        m = re.search(pattern, lowered)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None, None


def clip_context(row: Dict[str, str], max_chars: int) -> str:
    parts: List[str] = []
    for field in TEXT_FIELDS:
        text = normalize_text(row.get(field, ""))
        if text:
            parts.append(f"{field}: {text}")

    joined = "\n\n".join(parts)
    if len(joined) <= max_chars:
        return joined
    return joined[:max_chars]


def evidence_supported(value: Any, evidence: Optional[str], context: str) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.lower() in {"unknown", "null", ""}:
        return True
    if not evidence:
        return False

    ev = normalize_text(evidence).lower()
    return ev in context.lower()


def enforce_consistency(result: Dict[str, Any]) -> Dict[str, Any]:
    female_only = parse_bool(result.get("female_only"))
    male_only = parse_bool(result.get("male_only"))

    if female_only is True and male_only is True:
        result["female_only"] = None
        result["male_only"] = None
        result["gender_scope"] = "unknown"

    caste_scope = result.get("caste_scope")
    if caste_scope == "open_all":
        result["eligible_sc"] = True
        result["eligible_st"] = True
        result["eligible_obc"] = True
        result["eligible_ews"] = True
        result["eligible_general"] = True

    widow_exclusive = parse_bool(result.get("widow_exclusive"))
    if widow_exclusive is True:
        result["eligible_widowed"] = True
        if parse_bool(result.get("female_only")) is None:
            result["female_only"] = True

    return result


def sanitize_llm_result(result: Dict[str, Any], context: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    evidence = (
        result.get("evidence") if isinstance(result.get("evidence"), dict) else {}
    )

    for field in BOOL_FIELDS:
        out[field] = parse_bool(result.get(field))

    for field in AGE_FIELDS:
        out[field] = parse_number(result.get(field))

    out["income_ceiling"] = parse_number(result.get("income_ceiling"))

    for field, allowed in ALLOWED_TEXT_VALUES.items():
        raw = result.get(field)
        val = None if raw is None else str(raw).strip().lower()
        out[field] = val if val in allowed else None

    confidence = parse_number(result.get("llm_confidence"))
    out["llm_confidence"] = round(confidence, 4) if confidence is not None else None

    notes = result.get("llm_notes")
    out["llm_notes"] = normalize_text(str(notes)) if notes is not None else ""

    for field, value in list(out.items()):
        if field in {"llm_confidence", "llm_notes"}:
            continue
        ev = evidence.get(field)
        if not evidence_supported(value, ev, context):
            out[field] = None

    out = enforce_consistency(out)

    amin, amax = parse_age_range_from_text(context)
    if amin is not None and amax is not None:
        for amin_f, amax_f in [
            ("amin_general", "amax_general"),
            ("amin_sc", "amax_sc"),
            ("amin_st", "amax_st"),
            ("amin_obc", "amax_obc"),
            ("amin_ews", "amax_ews"),
        ]:
            if out.get(amin_f) is None:
                out[amin_f] = amin
            if out.get(amax_f) is None:
                out[amax_f] = amax

    return out


def cast_for_csv(field: str, value: Any) -> str:
    if value is None:
        return ""
    if field in BOOL_FIELDS:
        return "True" if bool(value) else "False"
    if field in AGE_FIELDS or field in {"income_ceiling", "llm_confidence"}:
        as_float = float(value)
        if as_float.is_integer():
            return str(int(as_float))
        return f"{as_float:.4f}".rstrip("0").rstrip(".")
    return str(value)


def merge_row(
    row: Dict[str, str], extracted: Dict[str, Any], overwrite_existing: bool
) -> Dict[str, str]:
    merged = dict(row)
    for field, value in extracted.items():
        existing = normalize_text(row.get(field, ""))
        if not overwrite_existing and existing != "":
            continue
        merged[field] = cast_for_csv(field, value)
    return merged


def ensure_columns(fieldnames: List[str]) -> List[str]:
    out = list(fieldnames)
    for field in BOOL_FIELDS + AGE_FIELDS + OPTIONAL_TEXT_FIELDS:
        if field not in out:
            out.append(field)
    return out


def _write_checkpoint(
    output_path: str, fieldnames: List[str], rows: List[Dict[str, str]]
) -> None:
    """Write all processed rows to disk (checkpoint)."""
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _already_processed(row: Dict[str, str]) -> bool:
    """Return True if this row was successfully enriched in a previous run."""
    return bool(
        (row.get("llm_confidence") or "").strip()
        and "LLM extraction failed" not in (row.get("llm_notes") or "")
    )


def process_csv(
    csv_path: str,
    llm: LocalLLMClient,
    output_path: str,
    max_rows: int,
    overwrite_existing: bool,
    max_context_chars: int,
    sleep_seconds: float,
    row_timeout: float = 45.0,
    checkpoint_every: int = 25,
) -> None:
    """
    Process CSV with:
    - Per-row timeout (row_timeout seconds) — skips hanging API calls
    - Checkpoint writes every `checkpoint_every` rows — safe to kill/resume
    - Resume support — rows already enriched in a previous run are skipped
    """
    # Load source rows
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        source_rows = list(reader)
        if reader.fieldnames is None:
            raise ValueError("CSV has no header row.")
        source_fieldnames = reader.fieldnames

    fieldnames = ensure_columns(source_fieldnames)

    # If output already exists (from a previous partial run), load it so we
    # can resume from where we left off.
    checkpoint: Dict[str, Dict[str, str]] = {}
    if output_path != csv_path:
        try:
            with open(output_path, "r", newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    slug = r.get("slug", "")
                    if slug:
                        checkpoint[slug] = r
            if checkpoint:
                print(f"Resuming: {len(checkpoint)} rows already in output file.")
        except FileNotFoundError:
            pass

    processed_rows: List[Dict[str, str]] = []
    skipped = enriched = failed = timed_out = 0

    for idx, source_row in enumerate(source_rows, start=1):
        if max_rows > 0 and idx > max_rows:
            processed_rows.append(source_row)
            continue

        slug = source_row.get("slug", "")

        # Resume: use checkpoint data if already successfully enriched
        if not overwrite_existing and slug in checkpoint:
            prev = checkpoint[slug]
            if _already_processed(prev):
                processed_rows.append(prev)
                skipped += 1
                continue

        context = clip_context(source_row, max_context_chars)
        if not context:
            processed_rows.append(source_row)
            continue

        # Per-row timeout using a thread executor so a hanging HTTP call
        # doesn't block the entire pipeline forever.
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                future = ex.submit(llm.extract, context)
                try:
                    raw = future.result(timeout=row_timeout)
                except concurrent.futures.TimeoutError:
                    raise TimeoutError(f"Row timed out after {row_timeout}s")

            clean = sanitize_llm_result(raw, context)
            merged = merge_row(source_row, clean, overwrite_existing=overwrite_existing)
            processed_rows.append(merged)
            enriched += 1

        except TimeoutError as exc:
            fallback = dict(source_row)
            fallback["llm_notes"] = f"LLM timed out: {exc}"
            processed_rows.append(fallback)
            timed_out += 1
            print(f"  ⚠ Row {idx} (slug={slug}) timed out — skipping")

        except Exception as exc:
            fallback = dict(source_row)
            fallback["llm_notes"] = f"LLM extraction failed: {exc}"
            processed_rows.append(fallback)
            failed += 1

        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

        if idx % checkpoint_every == 0:
            _write_checkpoint(output_path, fieldnames, processed_rows)
            print(f"Processed {idx} rows (enriched={enriched} skipped={skipped} "
                  f"failed={failed} timed_out={timed_out})...")

    # Final write
    _write_checkpoint(output_path, fieldnames, processed_rows)
    print(f"Done. Wrote {len(processed_rows)} rows to: {output_path} "
          f"(enriched={enriched} skipped={skipped} failed={failed} timed_out={timed_out})")
