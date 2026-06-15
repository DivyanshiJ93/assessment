"""
Smart ranking service for multi-dimension scheme scoring.

The LLM scores each scheme on 5 dimensions and returns a ranked list:
  final_score = benefit*0.35 + recency*0.25 + complexity*0.20 + popularity*0.15 + relevancy*0.05
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Ranking prompt
# ---------------------------------------------------------------------------

RANKING_SYSTEM_PROMPT = """
You are an expert scheme matcher and ranker for Indian government schemes.

Input:
- Structured user profile.
- 10-20 scheme names (as a JSON list of objects with 'scheme_name').

Tasks:
1) For each scheme name, use your knowledge of Indian government schemes to score it.
2) Score each candidate out of 100 for:
   - benefit_size_score (higher monetary/practical benefit is better)
   - recency_score (newer/currently active schemes score higher)
   - application_complexity_score (simpler application process scores higher)
   - popularity_score (widely known/used schemes score higher)
   - relevancy_score (fit to the user's profile and context)
   - confidence_score (your confidence in this recommendation)
3) Compute: final_score = 0.35*benefit_size_score + 0.25*recency_score + 0.20*application_complexity_score + 0.15*popularity_score + 0.05*relevancy_score

Rules:
- Return strict JSON only, no markdown, no prose outside JSON.
- Keep all scores in [0, 100].
- If you are unsure about a scheme, estimate conservatively.
- Rank ALL schemes provided.

Return JSON schema:
{
  "matches": [
    {
      "scheme_name": "string",
      "benefit_size_score": 0,
      "recency_score": 0,
      "application_complexity_score": 0,
      "popularity_score": 0,
      "relevancy_score": 0,
      "confidence_score": 0,
      "final_score": 0,
      "why_it_applies": "one sentence plain language explanation"
    }
  ]
}
""".strip()


def build_ranking_prompt(user_query: str, schemes: List[Dict[str, str]], top_k: int) -> str:
    payload = {
        "task": "rank_schemes_for_user",
        "user_query": user_query,
        "top_k": top_k,
        "schemes": schemes,
    }
    return json.dumps(payload, ensure_ascii=True, indent=2)


# ---------------------------------------------------------------------------
# Score helpers
# ---------------------------------------------------------------------------

def _to_float_score(value: Any) -> float:
    try:
        f = float(value)
        return max(0.0, min(100.0, f))
    except (TypeError, ValueError):
        return 0.0


def _recompute_final_score(item: Dict[str, Any]) -> float:
    return round(
        _to_float_score(item.get("benefit_size_score"))      * 0.35
        + _to_float_score(item.get("recency_score"))         * 0.25
        + _to_float_score(item.get("application_complexity_score")) * 0.20
        + _to_float_score(item.get("popularity_score"))      * 0.15
        + _to_float_score(item.get("relevancy_score"))       * 0.05,
        2,
    )


def _extract_json(text: str) -> Any:
    """Strip markdown fences and extract JSON from LLM response."""
    stripped = text.strip()
    # Remove ```json ... ``` or ``` ... ```
    stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"\s*```\s*$", "", stripped)
    stripped = stripped.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", stripped)
        if match:
            return json.loads(match.group(0))
        raise ValueError("LLM response did not contain valid JSON")


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class SmartRankingService:
    """
    Ranks a list of scheme names against a user profile using the LLM.
    Ranks schemes using weighted multi-dimension LLM scoring.
    """

    def __init__(self, llm_provider=None):
        from .reranking_service import _get_default_llm_provider, LANGCHAIN_AVAILABLE
        self._langchain = LANGCHAIN_AVAILABLE
        self._llm = llm_provider or _get_default_llm_provider()

    async def rank(
        self,
        scheme_names: List[str],
        user_query: str,
        top_k: int = 10,
    ) -> List[Dict[str, Any]]:
        """
        Rank scheme_names for the given user_query.

        Returns a list of dicts sorted by final_score descending:
          [{ scheme_name, final_score, benefit_size_score, recency_score,
             application_complexity_score, popularity_score, relevancy_score,
             confidence_score, why_it_applies }, ...]
        """
        if not scheme_names:
            return []

        schemes_payload = [{"scheme_name": n} for n in scheme_names]
        user_prompt = build_ranking_prompt(user_query, schemes_payload, top_k)

        try:
            raw_text = await self._call_llm(user_prompt)
            parsed = _extract_json(raw_text)
        except Exception as e:
            logger.error(f"SmartRankingService LLM call failed: {e}")
            return []  # caller falls back to original order

        raw_matches = parsed.get("matches", []) if isinstance(parsed, dict) else []
        if not isinstance(raw_matches, list):
            return []

        results = []
        for item in raw_matches:
            item = dict(item)
            for key in ("benefit_size_score", "recency_score", "application_complexity_score",
                        "popularity_score", "relevancy_score", "confidence_score"):
                item[key] = round(_to_float_score(item.get(key)), 2)
            item["final_score"] = _recompute_final_score(item)
            results.append(item)

        results.sort(key=lambda x: x.get("final_score", 0.0), reverse=True)
        return results[:max(1, top_k)]

    async def _call_llm(self, user_prompt: str) -> str:
        if self._langchain:
            from langchain_core.messages import HumanMessage, SystemMessage
            response = self._llm.invoke([
                SystemMessage(content=RANKING_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ])
            content = response.content
            if isinstance(content, list):
                content = "\n".join(
                    p if isinstance(p, str) else p.get("text", "") for p in content
                )
            return content
        response = self._llm.invoke([user_prompt])
        return response if isinstance(response, str) else str(response)
