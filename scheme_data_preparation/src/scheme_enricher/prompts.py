SYSTEM_PROMPT = (
    "You are a strict information extraction engine. "
    "Use ONLY the provided scheme context. "
    "Do not use external knowledge. "
    "If a value is not explicit or strongly implied in context, return null. "
    "Return JSON only, no markdown, no prose."
)

USER_PROMPT_TEMPLATE = """
Extract structured eligibility and targeting data for one scheme.

Rules:
1) Only use facts from provided text context.
2) If unknown, use null.
3) Booleans must be true/false/null.
4) Numeric age/income fields must be numbers or null.
5) Provide short evidence snippets copied from context for each non-null field.
6) Do not invent values.

Output JSON schema:
{
  "eligible_sc": bool|null,
  "eligible_st": bool|null,
  "eligible_obc": bool|null,
  "eligible_ews": bool|null,
  "eligible_general": bool|null,
  "caste_scope": "exclusive"|"multiple"|"open_all"|"unknown"|null,

  "amin_general": number|null,
  "amax_general": number|null,
  "amin_sc": number|null,
  "amax_sc": number|null,
  "amin_st": number|null,
  "amax_st": number|null,
  "amin_obc": number|null,
  "amax_obc": number|null,
  "amin_ews": number|null,
  "amax_ews": number|null,
  "amin_female": number|null,
  "amax_female": number|null,
  "amin_widowed": number|null,
  "amax_widowed": number|null,

  "female_only": bool|null,
  "male_only": bool|null,
  "gender_scope": "female_only"|"male_only"|"open_all"|"unknown"|null,
  "eligible_widowed": bool|null,
  "widow_exclusive": bool|null,

  "income_rule_type": "numeric"|"deprivation"|"not_income_based"|"unknown"|null,
  "income_ceiling": number|null,

  "area_type": "rural"|"urban"|"both"|"unknown"|null,
  "occ_type": "institutional"|"employee"|"farmer"|"entrepreneur"|"ex_serviceman"|"low_income_worker"|"professional"|"student"|"agri_professional"|"universal"|"unknown"|null,

  "eligible_pwd": bool|null,
  "eligible_minority": bool|null,

  "llm_confidence": number,
  "llm_notes": string,
  "evidence": {
    "field_name": "exact quote snippet from context"
  }
}

Scheme context:
{context}
""".strip()
