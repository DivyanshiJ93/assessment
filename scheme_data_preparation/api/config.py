"""Configuration management for the schemes API."""

import os
from functools import lru_cache


class Settings:
    """Application settings loaded from environment variables."""

    # MongoDB Configuration
    MONGODB_URI: str = os.getenv("MONGODB_URI", "")
    MONGODB_DB: str = os.getenv("MONGODB_DB", "jb_schemes")
    MONGODB_COLLECTION_MODE: str = os.getenv("MONGODB_COLLECTION_MODE", "state-wise")

    # API Configuration
    API_TITLE: str = "Jagruk Bharat Schemes API"
    API_DESCRIPTION: str = "RESTful API for fetching government schemes data"
    API_VERSION: str = "1.0.0"
    API_PREFIX: str = "/api/v1"

    # Server Configuration
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", 8000))
    ENV: str = os.getenv("ENV", "development").strip().lower()
    DEBUG: bool = (
        os.getenv("DEBUG", "").strip().lower()
        in {
            "1",
            "true",
            "yes",
            "on",
        }
        if os.getenv("DEBUG") is not None
        else (ENV == "development")
    )

    # CORS Configuration
    CORS_ORIGINS: list = [
        "http://localhost:3000",
        "http://localhost:5173",  # Vite default
        "http://localhost:5174",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        # Add your frontend deployment URL here
    ]

    # Pagination
    DEFAULT_PAGE_SIZE: int = 20
    MAX_PAGE_SIZE: int = 100

    # Cache
    CACHE_TTL_SECONDS: int = 3600  # 1 hour


@lru_cache()
def get_settings() -> Settings:
    """Get application settings (cached)."""
    return Settings()
