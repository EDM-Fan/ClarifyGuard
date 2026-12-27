"""All model calls. Works with any OpenAI-compatible endpoint (Qwen, Ollama, OpenAI)."""
import json
import os

from dotenv import load_dotenv
from pydantic import BaseModel

RETRIES = 2


class LLMError(RuntimeError):
    pass


def chat_json(prompt: str, model_cls: type[BaseModel]):
    from openai import OpenAI

    load_dotenv()
    client = OpenAI(api_key=os.environ["LLM_API_KEY"],
                    base_url=os.getenv("LLM_BASE_URL") or None)
    system = ("Reply with one JSON object only, matching this JSON schema:\n"
              + json.dumps(model_cls.model_json_schema()))
    error = ""
    for _ in range(RETRIES + 1):
        reply = client.chat.completions.create(
            model=os.environ["LLM_MODEL"], temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": prompt + error}])
        try:
            return model_cls.model_validate_json(reply.choices[0].message.content)
        except ValueError as e:
            error = f"\nYour last reply was invalid: {e}"
    raise LLMError(error)
