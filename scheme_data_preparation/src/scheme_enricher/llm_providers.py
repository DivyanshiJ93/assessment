import importlib
from typing import Any, Dict, Protocol, Type

from .models import LLMConfig


class ProviderError(ValueError):
    """Raised when provider configuration is invalid."""


class ProviderDependencyError(ImportError):
    """Raised when a provider-specific package is missing."""


class LLMProvider(Protocol):
    name: str

    def create_model(self, config: LLMConfig) -> Any:
        """Build and return a LangChain chat model instance."""


class GeminiProvider:
    name = "gemini"

    def create_model(self, config: LLMConfig) -> Any:
        try:
            chat_google_genai_module = importlib.import_module("langchain_google_genai")
            chat_google_genai_cls = getattr(
                chat_google_genai_module, "ChatGoogleGenerativeAI"
            )
        except (ImportError, AttributeError) as exc:
            raise ProviderDependencyError(
                "langchain-google-genai is required for provider=gemini. Install it via pip install langchain-google-genai"
            ) from exc

        return chat_google_genai_cls(
            model=config.model,
            google_api_key=config.api_key,
            temperature=config.temperature,
            timeout=config.timeout_seconds,
        )


class GroqProvider:
    name = "groq"

    def create_model(self, config: LLMConfig) -> Any:
        try:
            chat_groq_module = importlib.import_module("langchain_groq")
            chat_groq_cls = getattr(chat_groq_module, "ChatGroq")
        except (ImportError, AttributeError) as exc:
            raise ProviderDependencyError(
                "langchain-groq is required for provider=groq. Install it via pip install langchain-groq"
            ) from exc

        return chat_groq_cls(
            model=config.model,
            api_key=config.api_key,
            temperature=config.temperature,
            timeout=config.timeout_seconds,
        )


class OpenAIProvider:
    name = "openai"

    def create_model(self, config: LLMConfig) -> Any:
        try:
            chat_openai_module = importlib.import_module("langchain_openai")
            chat_openai_cls = getattr(chat_openai_module, "ChatOpenAI")
        except (ImportError, AttributeError) as exc:
            raise ProviderDependencyError(
                "langchain-openai is required for provider=openai. Install it via pip install langchain-openai"
            ) from exc

        kwargs: Dict[str, Any] = {
            "model": config.model,
            "api_key": config.api_key,
            "temperature": config.temperature,
            "timeout": config.timeout_seconds,
        }
        if config.base_url.strip():
            kwargs["base_url"] = config.base_url.strip()
        return chat_openai_cls(**kwargs)


class ProviderResolver:
    @staticmethod
    def resolve(config: LLMConfig) -> str:
        hint = (config.provider or "auto").strip().lower()
        if hint in {"gemini", "groq", "openai"}:
            return hint
        if hint != "auto":
            raise ProviderError(
                f"Unsupported provider hint '{config.provider}'. Use gemini, groq, openai, or auto."
            )

        model_l = (config.model or "").strip().lower()
        base_url_l = (config.base_url or "").strip().lower()
        key_l = (config.api_key or "").strip().lower()

        if "groq" in model_l or "llama-3" in model_l or key_l.startswith("gsk_"):
            return "groq"
        if (
            model_l.startswith("gpt")
            or model_l.startswith("o1")
            or model_l.startswith("o3")
            or model_l.startswith("o4")
            or key_l.startswith("sk-")
            or "openai.com" in base_url_l
        ):
            return "openai"
        if "gemini" in model_l or "googleapis.com" in base_url_l:
            return "gemini"
        return "gemini"


class ProviderFactory:
    _registry: Dict[str, Type[LLMProvider]] = {
        "gemini": GeminiProvider,
        "groq": GroqProvider,
        "openai": OpenAIProvider,
    }

    @classmethod
    def create_provider(cls, config: LLMConfig) -> LLMProvider:
        name = ProviderResolver.resolve(config)
        provider_cls = cls._registry.get(name)
        if provider_cls is None:
            raise ProviderError(
                f"Unsupported provider '{name}'. Supported providers: {', '.join(sorted(cls._registry))}."
            )
        return provider_cls()
