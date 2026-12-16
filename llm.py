"""One small Gemini call that returns JSON matching a schema, with retries."""
import os
import time
from pathlib import Path

from dotenv import load_dotenv

MODEL = os.environ.get("LLM_MODEL", "gemini-flash-lite-latest")


def gemini_json(prompt: str, schema: type, attempts: int = 4):
    """Return an instance of the pydantic `schema`."""
    from google import genai
    from google.genai import errors, types

    load_dotenv(Path(__file__).parent / ".env")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in .env")
    client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta"))
    config = types.GenerateContentConfig(
        temperature=0, response_mime_type="application/json", response_schema=schema)
    for attempt in range(1, attempts + 1):
        try:
            reply = client.models.generate_content(model=MODEL, contents=prompt, config=config)
            return schema.model_validate_json(reply.text)
        except errors.APIError as error:
            # Only busy or rate-limited replies are worth retrying.
            if error.code not in (429, 500, 503, 504) or attempt == attempts:
                raise
            time.sleep(5 * attempt)
