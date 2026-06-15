"""Scheme reranking service using LLM for intelligent score adjustment."""

import json
import logging
from typing import List, Dict, Any, Optional, Tuple
import os
from abc import ABC, abstractmethod

try:
    from langchain_core.messages import HumanMessage, SystemMessage

    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def invoke(self, messages: List) -> Any:
        """Invoke the LLM with messages."""
        pass


class MockLLMProvider(LLMProvider):
    """Mock LLM provider for testing without actual API calls."""

    def invoke(self, messages: List) -> Any:
        """Mock LLM response for demonstration."""

        class MockResponse:
            content = json.dumps(
                {
                    "rankings": [
                        {"scheme_name": "test_scheme_1", "adjustment_score": 0.5},
                        {"scheme_name": "test_scheme_2", "adjustment_score": -0.3},
                    ]
                }
            )

        return MockResponse()


class ReRankingPrompts:
    """Prompts for scheme reranking."""

    SYSTEM_PROMPT = """You are an expert in Indian government schemes and eligibility assessment. 
Your task is to analyze schemes based on user remarks and suggest adjustment scores that reflect how well each scheme matches the user's needs.

Each adjustment score should be between -1.0 and 1.0:
- Positive scores (0 to 1.0): Scheme is highly relevant to the remarks
- Negative scores (-1.0 to 0): Scheme is not relevant or conflicts with remarks
- 0: Neutral, no clear indication of relevance

Consider factors like:
1. Scheme relevance to mentioned needs/requirements
2. Alignment with eligibility criteria implied in remarks
3. Potential benefits match with user circumstances
4. Any contradictions between scheme requirements and remarks

Respond ONLY with valid JSON in this exact format:
{
    "rankings": [
        {
            "scheme_name": "scheme_name_here",
            "adjustment_score": 0.5
        }
    ]
}
"""

    @staticmethod
    def get_user_prompt(schemes: List[Dict[str, Any]], user_remarks: str) -> str:
        """Generate user prompt for reranking."""
        schemes_text = json.dumps(schemes, indent=2)
        return f"""Analyze these schemes and provide adjustment scores based on the user's remarks:

USER REMARKS: {user_remarks}

SCHEMES TO RANK:
{schemes_text}

For each scheme, provide an adjustment score between -1.0 and 1.0 that indicates how well it matches the user's remarks.
"""


class SchemeReRanker:
    """Service for reranking schemes using LLM."""

    def __init__(self, llm_provider: Optional[LLMProvider] = None):
        """
        Initialize the reranking service.

        Args:
            llm_provider: LLM provider instance. If None, uses mock provider.
        """
        self.llm_provider = llm_provider or self._get_default_provider()
        self.prompts = ReRankingPrompts()

    def _get_default_provider(self) -> LLMProvider:
        """Get the default LLM provider based on environment and dependencies."""
        if LANGCHAIN_AVAILABLE:
            try:
                return self._create_langchain_provider()
            except Exception as e:
                logger.warning(
                    f"Failed to initialize LangChain provider: {e}. Using mock provider."
                )
                return MockLLMProvider()
        return MockLLMProvider()

    def _create_langchain_provider(self) -> LLMProvider:
        """Create a LangChain-based LLM provider."""
        try:
            from .llm import ProviderFactory, LLMConfig

            # Get config from environment
            api_key = (
                os.getenv("LLM_API_KEY")
                or os.getenv("OPENAI_API_KEY")
                or os.getenv("GOOGLE_API_KEY")
            )
            provider = os.getenv("LLM_PROVIDER", "openai").lower()
            model = os.getenv("LLM_MODEL", "gpt-4-turbo")

            if not api_key:
                raise ValueError(
                    "No API key found. Set LLM_API_KEY, OPENAI_API_KEY, or GOOGLE_API_KEY"
                )

            config = LLMConfig(
                api_key=api_key,
                provider=provider,
                model=model,
                temperature=float(os.getenv("LLM_TEMPERATURE", "0.0")),
                timeout_seconds=int(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
            )

            provider_factory = ProviderFactory.create_provider(config)
            llm = provider_factory.create_model(config)

            class LangChainProvider(LLMProvider):
                def __init__(self, llm_model):
                    self.llm = llm_model

                def invoke(self, messages):
                    return self.llm.invoke(messages)

            return LangChainProvider(llm)
        except Exception as e:
            raise RuntimeError(f"Failed to create LangChain provider: {e}")

    async def rerank_schemes(
        self,
        schemes: List[Dict[str, Any]],
        user_remarks: str = "",
        model_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Rerank schemes using LLM.

        Args:
            schemes: List of schemes with at least 'scheme_name' and 'remarks' fields
            user_remarks: Optional user's remarks for reranking consideration (default: empty)
            model_name: Optional override for LLM model name

        Returns:
            Dict with adjustment scores and reasoning for each scheme
        """
        try:
            # Validate input
            if not schemes:
                raise ValueError("No schemes provided for reranking")

            # Prepare schemes for LLM
            schemes_for_llm = [
                {
                    "scheme_name": scheme.get("scheme_name", "Unknown"),
                    "remarks": scheme.get("remarks", ""),
                }
                for scheme in schemes
            ]

            # Generate prompt
            user_prompt = self.prompts.get_user_prompt(schemes_for_llm, user_remarks)

            # Call LLM
            logger.info(f"Calling LLM for reranking {len(schemes)} schemes")
            response = await self._call_llm(user_prompt)

            # Parse and validate response
            result = self._parse_llm_response(response, schemes_for_llm)

            return {
                "status": "success",
                "reranking_results": result,
                "schemes_count": len(schemes),
            }

        except Exception as e:
            logger.error(f"Error in scheme reranking: {e}")
            return {
                "status": "error",
                "error": str(e),
                "schemes_count": len(schemes) if schemes else 0,
            }

    async def _call_llm(self, user_prompt: str) -> str:
        """Call the LLM with the given prompt."""
        try:
            if LANGCHAIN_AVAILABLE:
                messages = [
                    SystemMessage(content=self.prompts.SYSTEM_PROMPT),
                    HumanMessage(content=user_prompt),
                ]
                response = self.llm_provider.invoke(messages)
                return response.content
            else:
                # Fallback for non-LangChain providers
                response = self.llm_provider.invoke([user_prompt])
                return response if isinstance(response, str) else str(response)
        except Exception as e:
            logger.error(f"LLM invocation failed: {e}")
            raise

    def _parse_llm_response(
        self,
        response_text: str,
        original_schemes: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Parse and validate LLM response.

        Args:
            response_text: Raw LLM response
            original_schemes: Original schemes list for reference

        Returns:
            Parsed and validated reranking results
        """
        try:
            # Extract JSON from response
            json_str = response_text
            if "{" in json_str:
                json_str = json_str[json_str.find("{") : json_str.rfind("}") + 1]

            parsed = json.loads(json_str)
            rankings = parsed.get("rankings", [])

            # Validate and enrich results
            results = []
            scheme_names = {s["scheme_name"] for s in original_schemes}

            for item in rankings:
                scheme_name = item.get("scheme_name", "")
                if scheme_name not in scheme_names:
                    logger.warning(
                        f"Scheme '{scheme_name}' not in original list, skipping"
                    )
                    continue

                # Validate and clamp score
                score = float(item.get("adjustment_score", 0))
                score = max(-1.0, min(1.0, score))  # Clamp to [-1.0, 1.0]

                results.append(
                    {
                        "scheme_name": scheme_name,
                        "adjustment_score": round(score, 2),
                        "reasoning": item.get("reasoning", ""),
                    }
                )

            # Add missing schemes with 0 score
            result_scheme_names = {r["scheme_name"] for r in results}
            for scheme in original_schemes:
                name = scheme["scheme_name"]
                if name not in result_scheme_names:
                    results.append(
                        {
                            "scheme_name": name,
                            "adjustment_score": 0.0,
                            "reasoning": "Not specifically analyzed",
                        }
                    )

            return sorted(results, key=lambda x: x["adjustment_score"], reverse=True)

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            logger.error(f"Failed to parse LLM response: {e}")
            logger.error(f"Response was: {response_text[:500]}")
            raise ValueError(f"Invalid LLM response format: {str(e)}")
