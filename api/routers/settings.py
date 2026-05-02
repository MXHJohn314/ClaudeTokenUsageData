from fastapi import APIRouter, Request
from api.models.settings import UserSettings, BudgetAlert

router = APIRouter()


@router.get("", response_model=UserSettings)
async def get_settings(request: Request):
    raise NotImplementedError


@router.put("", response_model=UserSettings)
async def update_settings(body: UserSettings, request: Request):
    raise NotImplementedError


@router.post("/alerts", response_model=BudgetAlert)
async def create_alert(alert: BudgetAlert, request: Request):
    raise NotImplementedError


@router.delete("/alerts/{alert_id}")
async def delete_alert(alert_id: str, request: Request):
    raise NotImplementedError
