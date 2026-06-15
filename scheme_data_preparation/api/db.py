"""MongoDB data access layer."""

import logging
from typing import List, Optional, Dict, Any
from motor.motor_asyncio import (
    AsyncIOMotorClient,
    AsyncIOMotorCollection,
    AsyncIOMotorDatabase,
)
from .config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class MongoDBService:
    """Service for MongoDB operations."""

    _client: Optional[Any] = None
    _db: Optional[Any] = None

    @classmethod
    async def connect(cls):
        """Establish MongoDB connection."""
        if not settings.MONGODB_URI:
            raise ValueError("MONGODB_URI is required. Set it in .env or the environment.")

        try:
            cls._client = AsyncIOMotorClient(settings.MONGODB_URI)
            cls._db = cls._client[settings.MONGODB_DB]
            # Verify connection
            await cls._client.admin.command("ping")
            logger.info(f"Connected to MongoDB: {settings.MONGODB_DB}")
        except Exception as e:
            cls._client = None
            cls._db = None
            logger.error(f"Failed to connect to MongoDB: {e}")
            raise

    @classmethod
    async def disconnect(cls):
        """Close MongoDB connection."""
        if cls._client is not None:
            cls._client.close()
            logger.info("Disconnected from MongoDB")

    @classmethod
    async def get_db(cls) -> Any:
        """Get the database instance."""
        if cls._db is None:
            await cls.connect()
        return cls._db

    @classmethod
    async def is_connected(cls) -> bool:
        """Check if MongoDB is connected."""
        try:
            if cls._client is None or cls._db is None:
                await cls.connect()
            await cls._client.admin.command("ping")
            return True
        except Exception:
            return False

    @staticmethod
    async def get_collection(state: str) -> Any:
        """Get collection for a specific state."""
        db = await MongoDBService.get_db()
        # State-wise mode: collection name is the state name
        collection_name = state.lower()
        return db[collection_name]

    @staticmethod
    async def get_all_states() -> List[str]:
        """Get list of all available states (collection names)."""
        db = await MongoDBService.get_db()
        try:
            collections = await db.list_collection_names()
            # Filter out system collections and get state names
            states = [c for c in collections if not c.startswith("system.")]
            return sorted(states)
        except Exception as e:
            logger.error(f"Error fetching states: {e}")
            return []

    @staticmethod
    async def get_check_eligibility_groups() -> List[str]:
        """Get list of all available check-eligibility groups (central, jharkhand, etc.)."""
        try:
            client = AsyncIOMotorClient(settings.MONGODB_URI)
            db = client["check_eligibility_database"]
            collections = await db.list_collection_names()
            # Filter out system collections
            groups = [c for c in collections if not c.startswith("system.")]
            client.close()
            return sorted(groups)
        except Exception as e:
            logger.error(f"Error fetching check-eligibility groups: {e}")
            return []

    @staticmethod
    async def get_check_eligibility_by_slug(
        group: str, slug: str
    ) -> Optional[Dict[str, Any]]:
        """Fetch check-eligibility scheme by slug from a specific group."""
        try:
            client = AsyncIOMotorClient(settings.MONGODB_URI)
            db = client["check_eligibility_database"]
            collection = db[group.lower()]
            document = await collection.find_one({"_id": slug})
            client.close()
            if document and "_id" in document:
                document["_id"] = str(document["_id"])
            return document
        except Exception as e:
            logger.error(f"Error fetching check-eligibility {slug} from {group}: {e}")
            raise

    @staticmethod
    async def get_schemes_by_state(
        state: str,
        page: int = 1,
        page_size: int = 20,
        skip: Optional[int] = None,
    ) -> tuple[List[Dict[str, Any]], int]:
        """Fetch schemes for a specific state with pagination."""
        collection = await MongoDBService.get_collection(state)

        try:
            # Get total count
            total = await collection.count_documents({})

            # Calculate skip if not provided
            if skip is None:
                skip = (page - 1) * page_size

            # Fetch paginated results
            cursor = collection.find({}).skip(skip).limit(page_size)
            schemes = await cursor.to_list(page_size)

            # Convert ObjectId to string if present
            for scheme in schemes:
                if "_id" in scheme:
                    scheme["_id"] = str(scheme["_id"])

            return schemes, total

        except Exception as e:
            logger.error(f"Error fetching schemes for {state}: {e}")
            raise

    @staticmethod
    async def get_scheme_by_slug(state: str, slug: str) -> Optional[Dict[str, Any]]:
        """Fetch a single scheme by slug."""
        collection = await MongoDBService.get_collection(state)

        try:
            scheme = await collection.find_one({"slug": slug})
            if scheme and "_id" in scheme:
                scheme["_id"] = str(scheme["_id"])
            return scheme
        except Exception as e:
            logger.error(f"Error fetching scheme {slug} from {state}: {e}")
            raise

    @staticmethod
    async def search_schemes(
        state: str,
        search_text: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[List[Dict[str, Any]], int]:
        """Search schemes by text in name."""
        collection = await MongoDBService.get_collection(state)

        try:
            # Create search query
            query = {
                "$or": [
                    {"scheme_name": {"$regex": search_text, "$options": "i"}},
                    {"tags": {"$regex": search_text, "$options": "i"}},
                ]
            }

            # Get total count for query
            total = await collection.count_documents(query)

            # Calculate skip
            skip = (page - 1) * page_size

            # Fetch results
            cursor = collection.find(query).skip(skip).limit(page_size)
            schemes = await cursor.to_list(page_size)

            # Convert ObjectId to string
            for scheme in schemes:
                if "_id" in scheme:
                    scheme["_id"] = str(scheme["_id"])

            return schemes, total

        except Exception as e:
            logger.error(f"Error searching schemes in {state}: {e}")
            raise

    @staticmethod
    async def get_state_stats(state: str) -> Dict[str, Any]:
        """Get statistics for a state's schemes."""
        collection = await MongoDBService.get_collection(state)

        try:
            total = await collection.count_documents({})

            if total == 0:
                return {
                    "state": state,
                    "total_schemes": 0,
                    "scheme_types": {},
                    "areas": [],
                    "levels": [],
                }

            # Aggregate statistics
            pipeline = [
                {
                    "$facet": {
                        "scheme_types": [
                            {"$group": {"_id": "$scheme_type", "count": {"$sum": 1}}}
                        ],
                        "areas": [
                            {"$group": {"_id": "$area_type"}},
                            {"$project": {"area": "$_id", "_id": 0}},
                        ],
                        "levels": [
                            {"$group": {"_id": "$level"}},
                            {"$project": {"level": "$_id", "_id": 0}},
                        ],
                    }
                }
            ]

            result = await collection.aggregate(pipeline).to_list(1)
            if result:
                agg = result[0]
                scheme_types_dict = {
                    item["_id"]: item["count"]
                    for item in agg.get("scheme_types", [])
                    if item["_id"]
                }
                areas = [item["area"] for item in agg.get("areas", []) if item["area"]]
                levels = [
                    item["level"] for item in agg.get("levels", []) if item["level"]
                ]

                return {
                    "state": state,
                    "total_schemes": total,
                    "scheme_types": scheme_types_dict,
                    "areas": sorted(areas),
                    "levels": sorted(levels),
                }
        except Exception as e:
            logger.error(f"Error getting stats for {state}: {e}")
            raise

        return {
            "state": state,
            "total_schemes": total,
            "scheme_types": {},
            "areas": [],
            "levels": [],
        }

    @staticmethod
    async def filter_schemes(
        state: str,
        filters: Dict[str, Any],
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[List[Dict[str, Any]], int]:
        """Filter schemes based on multiple criteria."""
        collection = await MongoDBService.get_collection(state)

        try:
            # Build query
            query = {}

            if "scheme_type" in filters and filters["scheme_type"]:
                query["scheme_type"] = filters["scheme_type"]

            if "level" in filters and filters["level"]:
                query["level"] = filters["level"]

            if "is_pwd_scheme" in filters and filters["is_pwd_scheme"] is not None:
                query["is_pwd_scheme"] = filters["is_pwd_scheme"]

            if (
                "is_minority_scheme" in filters
                and filters["is_minority_scheme"] is not None
            ):
                query["is_minority_scheme"] = filters["is_minority_scheme"]

            if "youth_only" in filters and filters["youth_only"] is not None:
                query["youth_only"] = filters["youth_only"]

            if "area_type" in filters and filters["area_type"]:
                query["area_type"] = filters["area_type"]

            if "gender" in filters and filters["gender"]:
                query["gender"] = {"$in": filters["gender"]}

            # Get total
            total = await collection.count_documents(query)

            # Calculate skip
            skip = (page - 1) * page_size

            # Fetch results
            cursor = collection.find(query).skip(skip).limit(page_size)
            schemes = await cursor.to_list(page_size)

            # Convert ObjectId
            for scheme in schemes:
                if "_id" in scheme:
                    scheme["_id"] = str(scheme["_id"])

            return schemes, total

        except Exception as e:
            logger.error(f"Error filtering schemes in {state}: {e}")
            raise
