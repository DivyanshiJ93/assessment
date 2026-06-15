"""Pydantic models and schemas for the API."""

from typing import Optional, List
from pydantic import BaseModel, Field


class Occupation(BaseModel):
    """Occupation category with specifics."""

    category: str
    specifics: List[str]


class SchemeBase(BaseModel):
    """Base schema for scheme data."""

    slug: str = ""
    scheme_name: str = ""
    age_ews: str = ""
    age_sc: str = ""
    age_general: str = ""
    age_obc: str = ""
    age_st: str = ""
    age_bpl: str = ""
    age_female: str = ""
    age_widowed: str = ""
    marriage_status: List[str] = Field(default_factory=list)
    eligible_caste: List[str] = Field(default_factory=list)
    eligible_BPL: bool = False
    income_range: str = ""
    area_type: str = ""
    occupation: List[Occupation] = Field(default_factory=list)
    gender: List[str] = Field(default_factory=list)
    scheme_type: str = ""
    is_pwd_scheme: bool = False
    is_minority_scheme: bool = False
    youth_only: bool = False
    llm_confidence_score: float = 0.0
    scheme_popularity_score: float = 0.0
    relevance_score: float = 0.0


class SchemeDetail(SchemeBase):
    """Full scheme details with optional raw fields."""

    eligibilityText: Optional[str] = None
    briefDescription: Optional[str] = None
    level: Optional[str] = None
    schemeCategory: Optional[str] = None
    tags: Optional[str] = None
    beneficiaryState: Optional[str] = None
    remarks: Optional[str] = None


class SchemeSummary(BaseModel):
    """Summary view of a scheme."""

    slug: str
    scheme_name: str
    scheme_type: str
    level: Optional[str] = None
    beneficiaryState: Optional[str] = None
    is_pwd_scheme: bool
    is_minority_scheme: bool
    youth_only: bool


class PaginationParams(BaseModel):
    """Common pagination parameters."""

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ListResponse(BaseModel):
    """Paginated list response."""

    data: List[SchemeDetail]
    total: int
    page: int
    page_size: int
    total_pages: int


class StateStatsResponse(BaseModel):
    """Statistics for a state's schemes."""

    state: str
    total_schemes: int
    scheme_types: dict
    areas: List[str]
    levels: List[str]


class CheckEligibilityResponse(BaseModel):
    """Check eligibility scheme data response (raw JSON form)."""

    _id: str
    data: dict = Field(default_factory=dict)

    class Config:
        """Allow arbitrary types."""

        arbitrary_types_allowed = True


class HealthResponse(BaseModel):
    """API health check response."""

    status: str
    version: str
    database: str
    mongodb_connected: bool


class ErrorResponse(BaseModel):
    """Error response."""

    error: str
    detail: Optional[str] = None
    request_id: Optional[str] = None


# Reranking Models
class SchemeForReranking(BaseModel):
    """Scheme data for reranking with minimal required fields."""

    scheme_name: str = Field(..., description="Name of the scheme")
    remarks: str = Field(default="", description="Additional remarks about the scheme")


class ReRankingAdjustment(BaseModel):
    """Adjustment score for a scheme from reranking."""

    scheme_name: str = Field(..., description="Name of the scheme")
    adjustment_score: float = Field(
        ...,
        ge=-1.0,
        le=1.0,
        description="Score adjustment (-1.0 to 1.0) for reranking. Positive: highly relevant, Negative: not relevant",
    )


class ReRankingRequest(BaseModel):
    """Request body for scheme reranking."""

    schemes: List[SchemeForReranking] = Field(
        ..., description="List of schemes to rerank"
    )


class ReRankingResponse(BaseModel):
    """Response from scheme reranking."""

    status: str = Field(..., description="Status of reranking operation")
    reranking_results: List[ReRankingAdjustment] = Field(
        default_factory=list,
        description="Sorted list of schemes with adjustment scores",
    )
    schemes_count: int = Field(..., description="Total number of schemes reranked")
    error: Optional[str] = Field(
        default=None, description="Error message if status is 'error'"
    )
