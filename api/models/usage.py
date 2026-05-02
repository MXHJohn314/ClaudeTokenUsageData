from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum


class ClaudeModel(str, Enum):
    OPUS_4_7    = "claude-opus-4-7"
    SONNET_4_6  = "claude-sonnet-4-6"
    HAIKU_4_5   = "claude-haiku-4-5-20251001"


class UsageEvent(BaseModel):
    model: ClaudeModel
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    feature_tag: str | None = None       # e.g. "chat", "search", "summarize"
    user_ref: str | None = None          # caller's own user ID for attribution
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class UsageResponse(UsageEvent):
    id: str
    user_id: str
    cost_usd: float


class UsageAggregate(BaseModel):
    period_start: datetime
    period_end: datetime
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    by_model: dict[str, float]
    by_feature: dict[str, float]
