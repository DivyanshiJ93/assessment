from dataclasses import dataclass


@dataclass
class LLMConfig:
    base_url: str
    model: str
    api_key: str
    timeout_seconds: int
    temperature: float
    provider: str = "auto"
