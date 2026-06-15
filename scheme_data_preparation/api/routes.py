"""API routes for schemes endpoints."""

import logging
from typing import List
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse
from .config import get_settings
from .models import (
    ListResponse,
    SchemeDetail,
    StateStatsResponse,
    CheckEligibilityResponse,
    ReRankingRequest,
    ReRankingResponse,
)
from .db import MongoDBService
from .reranking_service import SchemeReRanker

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter()


@router.get("/states", response_model=List[str], tags=["States"])
async def get_states():
    """Get list of all available states."""
    try:
        states = await MongoDBService.get_all_states()
        if not states:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No states data available",
            )
        return states
    except Exception as e:
        logger.error(f"Error fetching states: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch states",
        )


@router.get("/states/{state}/schemes", response_model=ListResponse, tags=["Schemes"])
async def get_schemes(
    state: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(
        settings.DEFAULT_PAGE_SIZE,
        ge=1,
        le=settings.MAX_PAGE_SIZE,
    ),
):
    """Get schemes for a specific state with pagination."""
    try:
        # Validate state
        states = await MongoDBService.get_all_states()
        if state.lower() not in states:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"State '{state}' not found",
            )

        # Fetch schemes
        schemes, total = await MongoDBService.get_schemes_by_state(
            state=state.lower(),
            page=page,
            page_size=page_size,
        )

        # Convert to SchemeDetail objects
        scheme_details = [SchemeDetail(**s) for s in schemes]

        # Calculate total pages
        total_pages = (total + page_size - 1) // page_size

        return ListResponse(
            data=scheme_details,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching schemes for {state}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch schemes",
        )


@router.get(
    "/states/{state}/schemes/{slug}", response_model=SchemeDetail, tags=["Schemes"]
)
async def get_scheme(state: str, slug: str):
    """Get a specific scheme by slug."""
    try:
        # Validate state
        states = await MongoDBService.get_all_states()
        if state.lower() not in states:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"State '{state}' not found",
            )

        # Fetch scheme
        scheme = await MongoDBService.get_scheme_by_slug(
            state=state.lower(),
            slug=slug,
        )

        if not scheme:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Scheme '{slug}' not found in {state}",
            )

        return SchemeDetail(**scheme)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching scheme {slug}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch scheme",
        )


@router.get(
    "/states/{state}/stats",
    response_model=StateStatsResponse,
    tags=["Statistics"],
)
async def get_state_stats(state: str):
    """Get statistics for a state's schemes."""
    try:
        # Validate state
        states = await MongoDBService.get_all_states()
        if state.lower() not in states:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"State '{state}' not found",
            )

        stats = await MongoDBService.get_state_stats(state=state.lower())
        return StateStatsResponse(**stats)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting stats for {state}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get statistics",
        )


# Check Eligibility endpoints
@router.get(
    "/check-eligibility/groups",
    response_model=List[str],
    tags=["Check Eligibility"],
)
async def get_check_eligibility_groups():
    """Get list of all available check-eligibility groups (central, jharkhand, etc.)."""
    try:
        groups = await MongoDBService.get_check_eligibility_groups()
        if not groups:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No check-eligibility groups available",
            )
        return groups
    except Exception as e:
        logger.error(f"Error fetching check-eligibility groups: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch check-eligibility groups",
        )


@router.get(
    "/check-eligibility/{group}/{slug}",
    tags=["Check Eligibility"],
)
async def get_check_eligibility_by_slug(group: str, slug: str):
    """Get check-eligibility data for a specific slug from a group."""
    try:
        # Validate group exists
        groups = await MongoDBService.get_check_eligibility_groups()
        if group.lower() not in groups:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Check-eligibility group '{group}' not found",
            )

        # Fetch check-eligibility data
        document = await MongoDBService.get_check_eligibility_by_slug(
            group=group.lower(),
            slug=slug,
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Check-eligibility scheme '{slug}' not found in group '{group}'",
            )

        # Return raw JSON response (preserving nested structure)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=document,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching check-eligibility {slug} from {group}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch check-eligibility data",
        )


# Batch endpoint for frontend bootstrap
@router.get(
    "/bulk/states/{state}",
    response_model=ListResponse,
    tags=["Bulk"],
)
async def get_all_schemes_bulk(
    state: str,
    limit: int = Query(1000, ge=1, le=5000),
):
    """Get all schemes for a state (for initial frontend load). Max 5000 per call."""
    try:
        # Validate state
        states = await MongoDBService.get_all_states()
        if state.lower() not in states:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"State '{state}' not found",
            )

        # Fetch schemes
        schemes, total = await MongoDBService.get_schemes_by_state(
            state=state.lower(),
            page=1,
            page_size=min(limit, 5000),
        )

        # Convert to SchemeDetail objects
        scheme_details = [SchemeDetail(**s) for s in schemes]

        return ListResponse(
            data=scheme_details,
            total=total,
            page=1,
            page_size=len(scheme_details),
            total_pages=1 if total <= limit else (total + limit - 1) // limit,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching bulk schemes for {state}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch bulk schemes",
        )


# Initialize reranking service
_reranker_instance = None


def get_reranker() -> SchemeReRanker:
    """Get or initialize the reranking service."""
    global _reranker_instance
    if _reranker_instance is None:
        _reranker_instance = SchemeReRanker()
    return _reranker_instance


@router.post(
    "/rerank",
    response_model=ReRankingResponse,
    tags=["Reranking"],
)
async def rerank_schemes(request: ReRankingRequest):
    """
    Rerank schemes based on user remarks using LLM analysis.

    The LLM analyzes schemes and generates adjustment scores (+/- from -1.0 to 1.0)
    which can be applied to original scores for reranking in the UI.

    Request body:
    - schemes: List of schemes with scheme_name and optional remarks


    Returns adjustment scores that can be added to original relevance scores.
    """
    try:
        # Validate input
        if not request.schemes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Schemes list cannot be empty",
            )

        # Convert to dict format for service
        schemes_data = [
            {
                "scheme_name": s.scheme_name,
                "remarks": s.remarks,
            }
            for s in request.schemes
        ]

        # Get reranker instance and process
        reranker = get_reranker()
        result = await reranker.rerank_schemes(
            schemes=schemes_data,
        )

        if result.get("status") == "error":
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=result.get("error", "Reranking failed"),
            )

        return ReRankingResponse(**result)

    except HTTPException:
        raise
    except ValueError as e:
        logger.error(f"Validation error in reranking: {e}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )
    except Exception as e:
        logger.error(f"Error in scheme reranking: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process scheme reranking",
        )
