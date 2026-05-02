"""
MCP server — exposes token counting + usage logging as tools Claude can call.
Runs locally alongside Claude Code. Logs usage to CTUD API after each response.
"""
import os
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ctud")
API_BASE = os.getenv("CTUD_API_URL", "http://localhost:8000")
API_KEY  = os.getenv("CTUD_API_KEY", "")


@mcp.tool()
async def count_tokens_exact(messages: list[dict], model: str = "claude-sonnet-4-6") -> dict:
    """Count tokens for a message array via Anthropic's count_tokens endpoint."""
    async with httpx.AsyncClient() as client:
        r = await client.post(
            f"{API_BASE}/v1/count/exact",
            json={"messages": messages, "model": model},
            headers={"X-API-Key": API_KEY},
        )
        return r.json()


@mcp.tool()
async def estimate_tokens(text: str, model: str = "claude-sonnet-4-6") -> dict:
    """Estimate token count locally without an API call."""
    async with httpx.AsyncClient() as client:
        r = await client.post(
            f"{API_BASE}/v1/count/estimate",
            json={"text": text, "model": model},
            headers={"X-API-Key": API_KEY},
        )
        return r.json()


@mcp.tool()
async def log_usage(model: str, input_tokens: int, output_tokens: int, feature_tag: str = "") -> dict:
    """Log a usage event to CTUD. Called automatically by the Stop hook."""
    async with httpx.AsyncClient() as client:
        r = await client.post(
            f"{API_BASE}/v1/usage",
            json={"model": model, "input_tokens": input_tokens,
                  "output_tokens": output_tokens, "feature_tag": feature_tag},
            headers={"X-API-Key": API_KEY},
        )
        return r.json()


if __name__ == "__main__":
    mcp.run()
