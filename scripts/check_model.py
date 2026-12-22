"""Send one short test message to the model, to check that your API key works.

Run it from the repository root:  python scripts/check_model.py
It reads GEMINI_API_KEY from the environment and never prints it.

Request format: Google's official API description at
https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta
"""

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

MODEL = "gemma-4-31b-it"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
PROMPT = "Reply with the single word: ready"
TIMEOUT_SECONDS = 120


def build_request(api_key: str) -> urllib.request.Request:
    """Build the request. The key goes in a header, so it never appears in the URL."""
    body = {
        "contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
        "generationConfig": {"temperature": 0},
    }
    return urllib.request.Request(
        URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )


def reply_text(payload: dict[str, Any]) -> str:
    """Join the reply's text parts, leaving out the model's thinking."""
    candidates = payload.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


def error_message(error: urllib.error.HTTPError) -> str:
    """Take Google's explanation out of an error response."""
    try:
        return str(json.loads(error.read())["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return "no further details"


def fail(message: str) -> int:
    print(f"FAILED: {message}", file=sys.stderr)
    return 1


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return fail("GEMINI_API_KEY is not set. Set it in this terminal, then try again.")
    # Checked here because Python's own error for a malformed header prints the key.
    if not all("!" <= character <= "~" for character in api_key):
        return fail("GEMINI_API_KEY has a space or unusual character. Copy it again.")

    print(f"Sending one test message to {MODEL}...")
    try:
        with urllib.request.urlopen(build_request(api_key), timeout=TIMEOUT_SECONDS) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        details = error_message(error).replace(api_key, "[hidden]")
        return fail(f"Google answered with error {error.code}: {details}")
    except OSError as error:
        return fail(f"Could not reach Google. Check your internet connection. ({error})")
    except ValueError:
        return fail("Google's reply was not valid JSON. Try again in a minute.")

    text = reply_text(payload)
    if not text:
        return fail("The model replied without any text. Try again in a minute.")
    print(f"OK. The model replied: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
