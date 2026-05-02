"""
MCP server — exposes token counting + usage logging as tools Claude can call.
Runs locally alongside Claude Code. Logs usage to CTUD API after each response.
"""
import os
import asyncio
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ctud")
API_BASE = os.getenv("CTUD_API_URL", "http://localhost:8000")
API_KEY  = os.getenv("CTUD_API_KEY", "")

_HEADERS = lambda: {"X-API-Key": API_KEY}  # noqa: E731  evaluated at call time


@mcp.tool()
async def count_tokens_exact(messages: list[dict], model: str = "claude-sonnet-4-6") -> dict:
    """Count tokens for a message array via Anthropic's count_tokens endpoint."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(
                f"{API_BASE}/v1/count/exact",
                json={"messages": messages, "model": model},
                headers=_HEADERS(),
            )
            r.raise_for_status()
            return r.json()
    except httpx.TimeoutException:
        return {"error": "request_timeout", "detail": "count_tokens_exact timed out after 10s"}
    except httpx.HTTPStatusError as exc:
        return {
            "error": "http_error",
            "status_code": exc.response.status_code,
            "detail": exc.response.text,
        }
    except httpx.RequestError as exc:
        return {"error": "connection_error", "detail": str(exc)}


@mcp.tool()
async def estimate_tokens(text: str, model: str = "claude-sonnet-4-6") -> dict:
    """Estimate token count locally without an API call."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(
                f"{API_BASE}/v1/count/estimate",
                json={"text": text, "model": model},
                headers=_HEADERS(),
            )
            r.raise_for_status()
            return r.json()
    except httpx.TimeoutException:
        return {"error": "request_timeout", "detail": "estimate_tokens timed out after 10s"}
    except httpx.HTTPStatusError as exc:
        return {
            "error": "http_error",
            "status_code": exc.response.status_code,
            "detail": exc.response.text,
        }
    except httpx.RequestError as exc:
        return {"error": "connection_error", "detail": str(exc)}


@mcp.tool()
async def log_usage(
    model: str,
    input_tokens: int,
    output_tokens: int,
    feature_tag: str = "",
) -> dict:
    """Log a usage event to CTUD. Called automatically by the Stop hook."""
    payload = {
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "feature_tag": feature_tag or None,
    }
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.post(
                    f"{API_BASE}/v1/usage",
                    json=payload,
                    headers=_HEADERS(),
                )
                r.raise_for_status()
                return r.json()
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(1)
        except httpx.HTTPStatusError as exc:
            return {
                "error": "http_error",
                "status_code": exc.response.status_code,
                "detail": exc.response.text,
            }

    return {"error": "connection_error", "detail": str(last_exc)}


@mcp.tool()
async def get_usage_summary(days: int = 7) -> dict:
    """Fetch aggregated usage statistics for the past N days from CTUD API."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(
                f"{API_BASE}/v1/usage/aggregate",
                params={"days": days},
                headers=_HEADERS(),
            )
            r.raise_for_status()
            return r.json()
    except httpx.TimeoutException:
        return {"error": "request_timeout", "detail": "get_usage_summary timed out after 15s"}
    except httpx.HTTPStatusError as exc:
        return {
            "error": "http_error",
            "status_code": exc.response.status_code,
            "detail": exc.response.text,
        }
    except httpx.RequestError as exc:
        return {"error": "connection_error", "detail": str(exc)}


if __name__ == "__main__":
    mcp.run()
