import argparse
import os

from .llm_client import LocalLLMClient
from .models import LLMConfig
from .pipeline import process_csv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract scheme eligibility fields with pluggable LLM providers (Gemini/Groq/OpenAI) and update CSV."
    )
    parser.add_argument("--csv", required=True, help="Input CSV path")
    parser.add_argument(
        "--output",
        default="",
        help="Output CSV path. If omitted, input file is overwritten.",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Optional endpoint hint for provider detection; kept for backward compatibility.",
    )
    parser.add_argument(
        "--model",
        default="gemini-1.5-flash",
        help="LLM model name, for example gemini-1.5-flash or llama-3.3-70b-versatile.",
    )
    parser.add_argument(
        "--provider",
        default=os.getenv("LLM_PROVIDER", "auto"),
        choices=["auto", "gemini", "groq", "openai"],
        help="LLM provider selection. auto detects by model/key.",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Provider API key. Uses LLM_API_KEY/GOOGLE_API_KEY/GROQ_API_KEY/OPENAI_API_KEY if omitted.",
    )
    parser.add_argument(
        "--timeout", type=int, default=120, help="Request timeout in seconds."
    )
    parser.add_argument(
        "--temperature", type=float, default=0.0, help="LLM temperature."
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=0,
        help="If > 0, process only first N rows.",
    )
    parser.add_argument(
        "--overwrite-existing",
        action="store_true",
        help="Overwrite non-empty existing target fields.",
    )
    parser.add_argument(
        "--max-context-chars",
        type=int,
        default=12000,
        help="Maximum context chars per row sent to LLM.",
    )
    parser.add_argument(
        "--sleep-seconds",
        type=float,
        default=0.0,
        help="Delay between requests to avoid overloading local server.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    output_path = args.output if args.output else args.csv

    config = LLMConfig(
        base_url=args.base_url,
        model=args.model,
        api_key=(
            args.api_key
            or os.getenv("LLM_API_KEY", "")
            or os.getenv("GOOGLE_API_KEY", "")
            or os.getenv("GROQ_API_KEY", "")
            or os.getenv("OPENAI_API_KEY", "")
        ),
        timeout_seconds=args.timeout,
        temperature=args.temperature,
        provider=args.provider,
    )
    llm = LocalLLMClient(config)

    process_csv(
        csv_path=args.csv,
        llm=llm,
        output_path=output_path,
        max_rows=args.max_rows,
        overwrite_existing=args.overwrite_existing,
        max_context_chars=args.max_context_chars,
        sleep_seconds=args.sleep_seconds,
    )


if __name__ == "__main__":
    main()
