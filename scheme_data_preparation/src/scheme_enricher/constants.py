TEXT_FIELDS = [
    "schemeName",
    "briefDescription",
    "eligibilityText",
    "benifits",
    "applicationProcess",
]

BOOL_FIELDS = [
    "eligible_sc",
    "eligible_st",
    "eligible_obc",
    "eligible_ews",
    "eligible_general",
    "eligible_widowed",
    "female_only",
    "male_only",
    "eligible_pwd",
    "eligible_minority",
    "widow_exclusive",
]

AGE_FIELDS = [
    "amin_general",
    "amax_general",
    "amin_sc",
    "amax_sc",
    "amin_st",
    "amax_st",
    "amin_obc",
    "amax_obc",
    "amin_ews",
    "amax_ews",
    "amin_female",
    "amax_female",
    "amin_widowed",
    "amax_widowed",
]

OPTIONAL_TEXT_FIELDS = [
    "caste_scope",
    "gender_scope",
    "income_rule_type",
    "income_ceiling",
    "area_type",
    "occ_type",
    "llm_confidence",
    "llm_notes",
]

ALLOWED_TEXT_VALUES = {
    "caste_scope": {"exclusive", "multiple", "open_all", "unknown", None},
    "gender_scope": {"female_only", "male_only", "open_all", "unknown", None},
    "income_rule_type": {"numeric", "deprivation", "not_income_based", "unknown", None},
    "area_type": {"rural", "urban", "both"},
    "occ_type": {
        "institutional",
        "employee",
        "farmer",
        "entrepreneur",
        "ex_serviceman",
        "low_income_worker",
        "professional",
        "student",
        "agri_professional",
        "universal",
        "unknown",
        None,
    },
}
