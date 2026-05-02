from fastapi import APIRouter, Request
from pydantic import BaseModel
import anthropic

router = APIRouter()


class CountRequest(BaseModel):
    messages: list[dict]
    model: str = "claude-sonnet-4-6"
    system: str | None = None


class CountResponse(BaseModel):
    input_tokens: int
    estimated_cost_usd: float


class EstimateRequest(BaseModel):
    text: str
    model: str = "claude-sonnet-4-6"


@router.post("/exact", response_model=CountResponse)
async def count_exact(body: CountRequest, request: Request):
    """Calls Anthropic's count_tokens endpoint — accurate, uses API credits."""
    client = anthropic.Anthropic()
    result = client.messages.count_tokens(
        model=body.model,
        messages=body.messages,
        system=body.system or anthropic.NOT_GIVEN,
    )
    cost = _estimate_cost(body.model, result.input_tokens, 0)
    return CountResponse(input_tokens=result.input_tokens, estimated_cost_usd=cost)


@router.post("/estimate", response_model=CountResponse)
async def count_estimate(body: EstimateRequest):
    """Local estimation — no API call, uses trained estimator model."""
    # stub — estimator agent will implement
    raise NotImplementedError


def _estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    # MTok prices as of 2026-05
    pricing = {
        "claude-opus-4-7":           (15.00, 75.00),
        "claude-sonnet-4-6":         (3.00,  15.00),
        "claude-haiku-4-5-20251001": (0.80,  4.00),
    }
    inp, out = pricing.get(model, (3.00, 15.00))
    return round((input_tokens * inp + output_tokens * out) / 1_000_000, 6)
