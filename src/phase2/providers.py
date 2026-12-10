"""Candidate generators. Each run gets fresh metering and a bounded inference allowance."""
import json
import os
from urllib import error, request

from src.schemas.contracts import FormalOptimizationModel
from .formulation import formulate


class GenerationError(Exception):
    """A candidate could not be obtained under the run configuration."""


class Offline:
    name = "opsor-grammar-v2"
    tokens = 0

    def generate(self, text, feedback, attempt):
        return formulate(text)


class ChatProvider:
    """JSON-only Chat Completions adapter for an explicitly selected model/endpoint."""
    def __init__(self, model, token_budget, seed=4015, endpoint=None):
        self.name = model
        self.budget = token_budget
        self.tokens = 0
        self.seed = seed
        self.endpoint = endpoint or os.getenv("OPT_CHAT_URL", "https://api.openai.com/v1/chat/completions")
        self.key = (os.getenv("OPENAI_API_KEY") if self.endpoint.startswith("https://api.openai.com/")
                    else os.getenv("OPT_CHAT_API_KEY"))
        if self.endpoint.startswith("https://api.openai.com/") and not self.key:
            raise ValueError("Set OPENAI_API_KEY to use the OpenAI endpoint.")

    def generate(self, text, feedback, attempt):
        system = ("Translate the operational text into a JSON optimization model. Use early and late as variable "
                  "names for two-shift inputs. Quote the complete source sentence for each constraint, including "
                  "punctuation. Return JSON only. Do not generate code. Schema: " +
                  json.dumps(FormalOptimizationModel.model_json_schema(), separators=(",", ":")))
        user = text + ("\nReview the previous attempt: " + feedback if feedback else "")
        # UTF-8 byte length plus chat framing is a conservative preflight for byte-level tokenizers.
        allowance = min(4096, self.budget - self.tokens - len((system + user).encode()) - 128)
        if allowance < 128:
            raise GenerationError("Insufficient remaining inference budget.")
        body = {"model": self.name, "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}],
                "temperature": 0, "seed": self.seed + attempt, "response_format": {"type": "json_object"},
                "max_completion_tokens": allowance}
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = request.Request(self.endpoint, data=json.dumps(body).encode(), headers=headers)
        try:
            with request.urlopen(req, timeout=60) as response:
                payload = json.load(response)
            self.tokens += int(payload["usage"]["total_tokens"])
            if self.tokens > self.budget:
                raise GenerationError("Endpoint reported usage above the configured budget.")
            content = payload["choices"][0]["message"]["content"]
            return FormalOptimizationModel.model_validate_json(content)
        except error.HTTPError as exc:
            raise GenerationError(f"Chat endpoint returned HTTP {exc.code}") from exc
        except (OSError, KeyError, TypeError, IndexError) as exc:
            raise GenerationError("Chat endpoint failed or omitted completion/usage data.") from exc
