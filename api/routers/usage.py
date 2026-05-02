from fastapi import APIRouter, Request, Query
from datetime import datetime, timedelta
from api.models.usage import UsageEvent, UsageResponse, UsageAggregate

router = APIRouter()


@router.post("", response_model=UsageResponse)
async def log_usage(event: UsageEvent, request: Request):
    """Ingest a usage event. Called by MCP server hook after each Claude response."""
    # stub — DB agent will implement
    raise NotImplementedError


@router.get("", response_model=list[UsageResponse])
async def get_usage(
    request: Request,
    since: datetime = Query(default=None),
    limit: int = Query(default=100, le=1000),
):
    raise NotImplementedError


@router.get("/aggregate", response_model=UsageAggregate)
async def get_aggregate(
    request: Request,
    days: int = Query(default=30, le=365),
):
    raise NotImplementedError
