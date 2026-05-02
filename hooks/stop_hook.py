#!/usr/bin/env python3
"""
Claude Code Stop hook — auto-logs token usage to CTUD after every Claude response.

Claude Code invokes this script when a session stops, piping a JSON event to stdin.
The hook must NEVER block or error — it wraps everything in try/except and uses a
short timeout so Claude Code is not delayed under any circumstances.
"""

import json
import os
import sys
import urllib.request
import urllib.error


def _post_usage(api_url: str, api_key: str, payload: dict) -> None:
    """Fire-and-forget POST to /v1/usage. Any failure is silently swallowed."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/v1/usage",
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-API-Key": api_key,
        },
        method="POST",
    )
    # 5 s timeout — never block Claude Code
    urllib.request.urlopen(req, timeout=5)


def main() -> None:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return

        event: dict = json.loads(raw)

        # Stop event shape (Claude Code SDK):
        # { "hook_event_name": "Stop", "session_id": "...",
        #   "usage": { "input_tokens": N, "output_tokens": N },
        #   "model": "claude-sonnet-4-6", ... }
        usage = event.get("usage") or {}
        input_tokens: int  = int(usage.get("input_tokens", 0))
        output_tokens: int = int(usage.get("output_tokens", 0))

        # Model: prefer event field, fall back to env
        model: str = (
            event.get("model")
            or os.environ.get("CTUD_MODEL", "claude-sonnet-4-6")
        )

        api_url: str = os.environ.get("CTUD_API_URL", "http://localhost:8000")
        api_key: str = os.environ.get("CTUD_API_KEY", "")

        # Nothing to log if both counts are zero (e.g. empty session)
        if input_tokens == 0 and output_tokens == 0:
            return

        payload = {
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }

        try:
            _post_usage(api_url, api_key, payload)
        except Exception:
            # Silently discard — hook must never block or raise
            pass

    except Exception:
        # Top-level guard: hook must never raise under any circumstances
        pass


if __name__ == "__main__":
    main()
