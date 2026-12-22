from fastapi import APIRouter

from app.api.v1.endpoints import contracts, decisions, health, items,auth,analyses, obligations, insights, notifications, google_auth,lifecycle

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(items.router, prefix="/items", tags=["items"])
api_router.include_router(decisions.router, prefix="/decisions", tags=["decisions"])
api_router.include_router(contracts.router, prefix="/contracts", tags=["contracts"])
api_router.include_router(auth.router, prefix="/auth", tags=["authentication"])
api_router.include_router(google_auth.router, prefix="/auth/google", tags=["authentication"])
api_router.include_router(analyses.router, tags=["analyses"])
# No prefix: the obligations routes carry their own full paths
# (/contracts/..., /analyses/..., /obligations/...).
api_router.include_router(obligations.router, tags=["obligations"])
api_router.include_router(insights.router, tags=["insights"])
api_router.include_router(notifications.router, tags=["notifications"])
api_router.include_router( lifecycle.router, tags=["Contract Lifecycle"],)