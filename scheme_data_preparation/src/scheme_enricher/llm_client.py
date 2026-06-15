import json
import re
from typing import Any, Dict

from langchain_core.messages import HumanMessage, SystemMessage

from .llm_providers import ProviderFactory
from .models import LLMConfig
from .prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE


class LocalLLMClient:
    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        if not self.config.api_key:
            raise ValueError(
                "API key is missing. Set GOOGLE_API_KEY/GROQ_API_KEY or pass --api-key."
            )
        provider = ProviderFactory.create_provider(config)
        self.provider = provider.name
        self._llm = provider.create_model(config)

    @staticmethod
    def content_to_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            return "\n".join(parts)
        return str(content)

    def invoke(self, messages: Any) -> Any:
        return self._llm.invoke(messages)

    @staticmethod
    def extract_json(raw: str) -> Dict[str, Any]:
        """
        Parse JSON from LLM response, stripping markdown code fences if present.
        GPT-4o-mini (and other models) sometimes wraps JSON in ```json ... ```.
        """
        text = raw.strip()

        # Strip markdown code fences: ```json ... ``` or ``` ... ```
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```\s*$", "", text)
        text = text.strip()

        # Extract the outermost {...} block in case of extra prose
        start = text.find("{")
        end   = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]

        return json.loads(text)

    def extract(self, context: str) -> Dict[str, Any]:
        # Use plain string replace instead of .format() — the template contains
        # literal { } in the JSON schema that .format() would misparse as variables.
        user_content = USER_PROMPT_TEMPLATE.replace("{context}", context)
        message = self.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=user_content),
            ]
        )
        content = self.content_to_text(message.content)
        try:
            return self.extract_json(content)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"LLM did not return valid JSON: {content[:300]}") from exc
