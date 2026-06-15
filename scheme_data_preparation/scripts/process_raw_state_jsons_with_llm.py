from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from prompts.p2 import P1_SYSTEM_PROMPT, build_p1_user_prompt
from scheme_enricher.llm_client import LocalLLMClient
from scheme_enricher.models import LLMConfig


DEFAULT_INPUT_DIR = ROOT / "data" / "raw" / "missing_central"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" /"v1_missing_only_central"
DEFAULT_LOGS_DIR = ROOT / "logs" / "v1_missing_only_central_missing"


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


@dataclass(frozen=True)
class StateJob:
    input_path: str
    output_dir: str
    logs_dir: str
    model: str
    provider: str
    api_key: str
    timeout_seconds: int
    temperature: float
    batch_size: int
    max_retries: int
    retry_wait_seconds: float
    max_retry_wait_seconds: float
    overwrite: bool


@dataclass(frozen=True)
class StateResult:
    state: str
    success: bool
    output_path: str
    log_dir: str
    processed_count: int
    failed_batches: List[int]
    error: str = ""


def _load_env_file(env_path: Path) -> None:
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or key in os.environ:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]

        os.environ[key] = value


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _write_text(path: Path, text: str) -> None:
    _ensure_dir(path.parent)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    _write_text(path, json.dumps(payload, ensure_ascii=True, indent=2) + "\n")


def _normalize_name(stem: str) -> str:
    normalized = re.sub(r"[^0-9A-Za-z]+", "_", stem.lower())
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return normalized or "output"


def _build_run_dir(base_logs_dir: Path, state_name: str) -> Path:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = base_logs_dir / state_name / run_id
    _ensure_dir(run_dir)
    return run_dir


def _setup_logger(log_file: Path) -> logging.Logger:
    logger = logging.getLogger(f"process_raw_state_jsons_with_llm.{log_file.stem}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )

    logger.addHandler(file_handler)
    logger.propagate = False
    return logger


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _normalize_schemes_payload(context_json: Any) -> List[Dict[str, Any]]:
    if isinstance(context_json, list):
        result = [item for item in context_json if isinstance(item, dict)]
        if not result:
            raise ValueError("State JSON list has no object items.")
        return result
    if isinstance(context_json, dict):
        return [context_json]
    raise ValueError("State JSON must be an object or an array of objects.")


def _chunk_schemes(
    schemes: Sequence[Dict[str, Any]], batch_size: int
) -> List[List[Dict[str, Any]]]:
    if batch_size <= 0:
        raise ValueError("batch_size must be > 0")
    return [
        list(schemes[index : index + batch_size])
        for index in range(0, len(schemes), batch_size)
    ]


def _format_json_decode_error(err: json.JSONDecodeError, text: str) -> str:
    lines = text.splitlines()
    start = max(1, err.lineno - 3)
    end = min(len(lines), err.lineno + 3)
    snippet: List[str] = []
    for line_no in range(start, end + 1):
        prefix = ">" if line_no == err.lineno else " "
        snippet.append(f"{prefix} {line_no:6d}: {lines[line_no - 1]}")
    return (
        f"JSON parse error: {err.msg} at line {err.lineno}, column {err.colno}, pos {err.pos}\n"
        + "\n".join(snippet)
    )


def _extract_model_payload(text: str) -> Any:
    stripped = text.strip()

    if re.match(r'^\s*\[\s*"[A-Za-z0-9_]+"\s*:', stripped):
        stripped = re.sub(r"^\s*\[", "[{", stripped, count=1)
        stripped = re.sub(r"\]\s*$", "}]", stripped, count=1)

    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    match = re.search(r"\[[\s\S]*\]|\{[\s\S]*\}", stripped)
    if not match:
        raise ValueError("Model response does not contain valid JSON content.")

    candidate = match.group(0)
    if re.match(r'^\s*\[\s*"[A-Za-z0-9_]+"\s*:', candidate):
        candidate = re.sub(r"^\s*\[", "[{", candidate, count=1)
        candidate = re.sub(r"\]\s*$", "}]", candidate, count=1)

    try:
        return json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ValueError(_format_json_decode_error(exc, candidate)) from exc


def _ensure_array(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        result = [item for item in payload if isinstance(item, dict)]
        if not result:
            raise ValueError("Model returned JSON array but no object items.")
        return result
    if isinstance(payload, dict):
        return [payload]
    raise ValueError("Model JSON payload must be an object or array of objects.")


def _is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "429" in text
        or "resource_exhausted" in text
        or "rate limit" in text
        or "quota exceeded" in text
    )


def _is_daily_quota_exhausted(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "perday" in text
        or "per_day" in text
        or "requestsperday" in text
        or "per day" in text
    )


def _parse_retry_delay_seconds(exc: Exception) -> float | None:
    text = str(exc)
    patterns = [
        r"retry in\s+([0-9]+(?:\.[0-9]+)?)s",
        r"retrydelay['\"]?\s*[:=]\s*['\"]([0-9]+(?:\.[0-9]+)?)s['\"]",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                return None
    return None


def _mask_api_key(api_key: str) -> str:
    if not api_key:
        return ""
    return "***masked***"


def run_extraction_batch(
    llm_client: LocalLLMClient,
    schemes_batch: Sequence[Dict[str, Any]],
    batch_index: int,
    run_dir: Path,
    logger: logging.Logger,
    max_retries: int,
    retry_wait_seconds: float,
    max_retry_wait_seconds: float,
) -> List[Dict[str, Any]]:
    batch_dir = run_dir / "batches" / f"batch_{batch_index:04d}"
    _ensure_dir(batch_dir)

    logger.info(
        "Batch %s: running extraction for %s schemes", batch_index, len(schemes_batch)
    )

    _write_json(batch_dir / "input_schemes.json", schemes_batch)

    user_prompt = build_p1_user_prompt(schemes_batch)
    _write_text(batch_dir / "prompt_user.txt", user_prompt)

    messages = [
        SystemMessage(content=P1_SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    attempt = 0
    while True:
        try:
            message = llm_client.invoke(messages)
            break
        except Exception as exc:
            if not _is_rate_limit_error(exc):
                raise
            if _is_daily_quota_exhausted(exc):
                raise RuntimeError(
                    f"Daily quota exhausted while running batch {batch_index}: {exc}"
                ) from exc

            attempt += 1
            if attempt > max_retries:
                raise RuntimeError(
                    f"Batch {batch_index} exhausted retry budget ({max_retries}) after rate-limit errors: {exc}"
                ) from exc

            suggested_wait = _parse_retry_delay_seconds(exc)
            if suggested_wait is not None:
                wait_seconds = suggested_wait
            else:
                wait_seconds = retry_wait_seconds * (2 ** (attempt - 1))
            wait_seconds = min(max_retry_wait_seconds, max(1.0, wait_seconds))

            _write_text(
                batch_dir / f"retry_{attempt:02d}.txt",
                "\n".join(
                    [
                        f"attempt={attempt}/{max_retries}",
                        f"wait_seconds={wait_seconds}",
                        f"error={exc}",
                    ]
                )
                + "\n",
            )
            logger.warning(
                "Batch %s: rate-limited (attempt %s/%s). Waiting %.1fs before retry.",
                batch_index,
                attempt,
                max_retries,
                wait_seconds,
            )

    content = llm_client.content_to_text(message.content)
    _write_text(batch_dir / "raw_response.txt", content)

    parsed = _extract_model_payload(content)
    extracted = _ensure_array(parsed)
    _write_json(batch_dir / "parsed_output.json", extracted)

    logger.info("Batch %s: parsed %s output objects", batch_index, len(extracted))
    return extracted


def _build_llm_client(job: StateJob) -> LocalLLMClient:
    config = LLMConfig(
        base_url="",
        model=job.model,
        api_key=job.api_key,
        timeout_seconds=job.timeout_seconds,
        temperature=job.temperature,
        provider=job.provider,
    )
    return LocalLLMClient(config)


def process_state_job(job: StateJob) -> StateResult:
    state_path = Path(job.input_path)
    state_name = _normalize_name(state_path.stem)
    run_dir = _build_run_dir(Path(job.logs_dir), state_name)
    logger = _setup_logger(run_dir / "run.log")
    output_path = Path(job.output_dir) / f"{state_name}.json"

    safe_args = {
        "input_path": str(state_path),
        "output_path": str(output_path),
        "logs_dir": job.logs_dir,
        "model": job.model,
        "provider": job.provider,
        "api_key": _mask_api_key(job.api_key),
        "timeout_seconds": job.timeout_seconds,
        "temperature": job.temperature,
        "batch_size": job.batch_size,
        "max_retries": job.max_retries,
        "retry_wait_seconds": job.retry_wait_seconds,
        "max_retry_wait_seconds": job.max_retry_wait_seconds,
        "overwrite": job.overwrite,
    }
    _write_json(run_dir / "args.json", safe_args)

    try:
        context_json = _load_json(state_path)
        schemes_payload = _normalize_schemes_payload(context_json)
        batches = _chunk_schemes(schemes_payload, job.batch_size)

        logger.info("Processing state file %s", state_path.name)
        logger.info(
            "Total schemes: %s | batch size: %s | total batches: %s",
            len(schemes_payload),
            job.batch_size,
            len(batches),
        )

        _write_json(
            run_dir / "input_summary.json",
            {
                "state_file": state_path.name,
                "total_schemes": len(schemes_payload),
                "batch_size": job.batch_size,
                "total_batches": len(batches),
            },
        )
        _write_json(run_dir / "normalized_input_preview.json", schemes_payload[:5])

        if not schemes_payload:
            _ensure_dir(Path(job.output_dir))
            _write_json(output_path, [])
            _write_json(
                run_dir / "run_summary.json",
                {
                    "state_file": state_path.name,
                    "total_schemes": 0,
                    "batch_size": job.batch_size,
                    "total_batches": 0,
                    "failed_batches": [],
                    "merged_output_count": 0,
                    "stopped_early": False,
                    "stop_reason": "empty_input",
                    "output_written": True,
                    "output_path": str(output_path),
                },
            )
            return StateResult(
                state=state_name,
                success=True,
                output_path=str(output_path),
                log_dir=str(run_dir),
                processed_count=0,
                failed_batches=[],
            )

        llm_client = _build_llm_client(job)

        merged: List[Dict[str, Any]] = []
        failed_batches: List[int] = []
        stopped_early = False
        stop_reason = ""

        for idx, batch in enumerate(batches, start=1):
            try:
                batch_out = run_extraction_batch(
                    llm_client=llm_client,
                    schemes_batch=batch,
                    batch_index=idx,
                    run_dir=run_dir,
                    logger=logger,
                    max_retries=job.max_retries,
                    retry_wait_seconds=job.retry_wait_seconds,
                    max_retry_wait_seconds=job.max_retry_wait_seconds,
                )
                merged.extend(batch_out)
            except Exception as exc:
                failed_batches.append(idx)
                batch_dir = run_dir / "batches" / f"batch_{idx:04d}"
                _ensure_dir(batch_dir)
                _write_text(
                    batch_dir / "error.txt",
                    "\n".join(
                        [
                            f"Batch {idx} failed: {exc}",
                            "",
                            "Traceback:",
                            traceback.format_exc(),
                        ]
                    ),
                )
                logger.exception("Batch %s failed", idx)
                stopped_early = True
                stop_reason = "batch_failure"
                break

        _ensure_dir(Path(job.output_dir))
        output_written = False
        if job.overwrite or not output_path.exists():
            _write_json(output_path, merged)
            output_written = True

        _write_json(
            run_dir / "run_summary.json",
            {
                "state_file": state_path.name,
                "total_schemes": len(schemes_payload),
                "batch_size": job.batch_size,
                "total_batches": len(batches),
                "failed_batches": failed_batches,
                "merged_output_count": len(merged),
                "stopped_early": stopped_early,
                "stop_reason": stop_reason,
                "output_written": output_written,
                "output_path": str(output_path),
            },
        )

        return StateResult(
            state=state_name,
            success=not failed_batches and not stopped_early,
            output_path=str(output_path),
            log_dir=str(run_dir),
            processed_count=len(merged),
            failed_batches=failed_batches,
            error=stop_reason,
        )
    except Exception as exc:
        _write_text(
            run_dir / "error.txt",
            "\n".join(
                [
                    f"State processing failed for {state_path.name}: {exc}",
                    "",
                    "Traceback:",
                    traceback.format_exc(),
                ]
            ),
        )
        logger.exception("State processing failed")
        return StateResult(
            state=state_name,
            success=False,
            output_path=str(output_path),
            log_dir=str(run_dir),
            processed_count=0,
            failed_batches=[],
            error=str(exc),
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Process every raw state JSON file with the LLM and write state outputs to data/processed/v1."
        )
    )
    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_INPUT_DIR),
        help="Directory containing raw state JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory where processed state JSON files will be written.",
    )
    parser.add_argument(
        "--logs-dir",
        default=str(DEFAULT_LOGS_DIR),
        help="Directory where state-wise logs will be written.",
    )
    parser.add_argument(
        "--model",
        default=_env_str("LLM_MODEL", "gpt-5.4-mini"),
        help="LLM model name. Defaults to gpt-5.4-mini.",
    )
    parser.add_argument(
        "--provider",
        default=_env_str("LLM_PROVIDER", "openai"),
        choices=["auto", "gemini", "groq", "openai"],
        help="LLM provider. Defaults to openai.",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv(
            "LLM_API_KEY",
            os.getenv(
                "OPENAI_API_KEY",
                os.getenv("GOOGLE_API_KEY", os.getenv("GROQ_API_KEY", "")),
            ),
        ),
        help="Provider API key. Uses LLM_API_KEY/OPENAI_API_KEY/GOOGLE_API_KEY/GROQ_API_KEY if omitted.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=_env_int("LLM_BATCH_SIZE", 20),
        help="Number of schemes per LLM request.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=_env_int("LLM_WORKERS", 5),
        help="Number of state files to process in parallel.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=_env_int("LLM_TIMEOUT_SECONDS", 420),
        help="LLM request timeout in seconds.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=_env_float("LLM_TEMPERATURE", 0.0),
        help="LLM sampling temperature.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=_env_int("LLM_MAX_RETRIES", 4),
        help="Max retries per batch for rate-limit errors.",
    )
    parser.add_argument(
        "--retry-wait-seconds",
        type=float,
        default=_env_float("LLM_RETRY_WAIT_SECONDS", 15.0),
        help="Base retry wait seconds when the server does not give a delay.",
    )
    parser.add_argument(
        "--max-retry-wait-seconds",
        type=float,
        default=_env_float("LLM_MAX_RETRY_WAIT_SECONDS", 180.0),
        help="Upper bound for retry wait seconds.",
    )
    parser.add_argument(
        "--states",
        nargs="*",
        default=[],
        help=(
            "Optional list of states to process. Use file stems such as odisha or west_bengal."
        ),
    )
    parser.add_argument(
        "--no-overwrite",
        action="store_false",
        dest="overwrite",
        help="Do not overwrite an existing processed output file.",
    )
    parser.set_defaults(overwrite=True)
    return parser.parse_args()


def _collect_state_files(
    input_dir: Path, requested_states: Iterable[str]
) -> List[Path]:
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    state_files = sorted(input_dir.glob("*.json"))
    if not state_files:
        return []

    requested = {
        _normalize_name(
            Path(state).stem if str(state).lower().endswith(".json") else str(state)
        )
        for state in requested_states
        if str(state).strip()
    }
    if not requested:
        return state_files

    return [path for path in state_files if _normalize_name(path.stem) in requested]


def main() -> int:
    _load_env_file(ROOT / ".env")
    args = parse_args()

    if args.batch_size < 1:
        print("Invalid --batch-size; must be >= 1", file=sys.stderr)
        return 1
    if args.workers < 1:
        print("Invalid --workers; must be >= 1", file=sys.stderr)
        return 1
    if args.max_retries < 0:
        print("Invalid --max-retries; must be >= 0", file=sys.stderr)
        return 1
    if args.retry_wait_seconds <= 0 or args.max_retry_wait_seconds <= 0:
        print(
            "Invalid retry wait values; --retry-wait-seconds and --max-retry-wait-seconds must be > 0",
            file=sys.stderr,
        )
        return 1

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    logs_dir = Path(args.logs_dir)

    try:
        state_files = _collect_state_files(input_dir, args.states)
    except Exception as exc:
        print(f"Failed to collect state files: {exc}", file=sys.stderr)
        return 1

    if not state_files:
        print(f"No JSON files found in {input_dir}", file=sys.stderr)
        return 1

    _ensure_dir(output_dir)
    _ensure_dir(logs_dir)

    jobs = [
        StateJob(
            input_path=str(path),
            output_dir=str(output_dir),
            logs_dir=str(logs_dir),
            model=args.model,
            provider=args.provider,
            api_key=args.api_key,
            timeout_seconds=args.timeout,
            temperature=args.temperature,
            batch_size=args.batch_size,
            max_retries=args.max_retries,
            retry_wait_seconds=args.retry_wait_seconds,
            max_retry_wait_seconds=args.max_retry_wait_seconds,
            overwrite=args.overwrite,
        )
        for path in state_files
    ]

    print(
        f"Processing {len(jobs)} state file(s) with {args.workers} worker(s).",
        file=sys.stderr,
    )

    results: List[StateResult] = []
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        future_map = {executor.submit(process_state_job, job): job for job in jobs}
        for index, future in enumerate(as_completed(future_map), start=1):
            job = future_map[future]
            state_name = _normalize_name(Path(job.input_path).stem)
            try:
                result = future.result()
            except Exception as exc:
                result = StateResult(
                    state=state_name,
                    success=False,
                    output_path=str(Path(job.output_dir) / f"{state_name}.json"),
                    log_dir=str(Path(job.logs_dir) / state_name),
                    processed_count=0,
                    failed_batches=[],
                    error=str(exc),
                )
            results.append(result)

            status = "OK" if result.success else "FAILED"
            print(
                f"[{index}/{len(jobs)}] {status} {result.state} -> {result.output_path}",
                file=sys.stderr,
            )

    success_count = sum(1 for result in results if result.success)
    failure_count = len(results) - success_count
    print(
        f"Completed {success_count}/{len(results)} state file(s) successfully.",
        file=sys.stderr,
    )

    if failure_count:
        print(
            f"{failure_count} state file(s) failed. Check logs under {logs_dir}.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
