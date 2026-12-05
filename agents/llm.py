"""Mistral calls with typed outputs, traced as Langfuse generations with token usage and cost.

`LLM_OFFLINE=true` replaces the Mistral call with a deterministic answer given by the caller. It exists only to
test the flow and the traces without a working key; it is off by default.
"""
import json
import os
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel

from common import config, tracing

PROMPTS_DIR = Path(__file__).parent / "prompts"

# List prices in EUR per million tokens (input, output). To verify against the Mistral pricing page;
# override with MISTRAL_PRICE_<MODEL>=in,out (model name upper-cased, dashes and dots as underscores).
PRICES_EUR_PER_M = {
    "mistral-large": (0.5, 1.5),
    "mistral-medium": (0.4, 2.0),
    "mistral-small": (0.1, 0.3),
    "ministral": (0.1, 0.1),
}

# Large 4 thinks before answering: leave room for the thinking tokens.
MAX_TOKENS = 8000

T = TypeVar("T", bound=BaseModel)
_client = None


def offline() -> bool:
    return os.getenv("LLM_OFFLINE", "false").strip().lower() in {"1", "true", "yes", "on"}


def prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def price(model: str) -> tuple[float, float]:
    override = os.getenv("MISTRAL_PRICE_" + model.upper().replace("-", "_").replace(".", "_"))
    if override:
        price_in, price_out = override.split(",")
        return float(price_in), float(price_out)
    for prefix, prices in PRICES_EUR_PER_M.items():
        if model.startswith(prefix):
            return prices
    return PRICES_EUR_PER_M["mistral-large"]


def _mistral():
    global _client
    if _client is None:
        from mistralai.client import Mistral

        _client = Mistral(api_key=config.MISTRAL_API_KEY)
    return _client


def _text(content) -> str:
    """Reasoning models return a list of chunks (thinking, then text); small models return a string."""
    if isinstance(content, str):
        return content
    return "".join(chunk.text for chunk in content or [] if getattr(chunk, "type", "") == "text")


def _json_text(content) -> str:
    text = _text(content).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return text


def _usage(response) -> tuple[int, int, int]:
    """Prompt tokens, completion tokens (thinking included) and thinking tokens alone."""
    usage = response.usage
    details = getattr(usage, "completion_tokens_details", None)
    reasoning = (getattr(details, "reasoning_tokens", None) if details is not None and not isinstance(details, dict)
                 else (details or {}).get("reasoning_tokens")) or 0
    return usage.prompt_tokens or 0, usage.completion_tokens or 0, reasoning


def _record_generation(obs, recorder, model: str, output, usage_in: int, usage_out: int, reasoning: int = 0) -> None:
    price_in, price_out = price(model)
    cost_in, cost_out = usage_in * price_in / 1e6, usage_out * price_out / 1e6
    recorder.add_cost(cost_in + cost_out)
    if obs is not None:
        obs.update(model=model, output=output,
                   usage_details={"input": usage_in, "output": usage_out, "total": usage_in + usage_out},
                   cost_details={"input": cost_in, "output": cost_out, "total": cost_in + cost_out},
                   metadata={"offline": offline(), "currency": "EUR", "reasoning_tokens": reasoning,
                             "note": "output tokens include reasoning tokens"})


def ask_json(recorder, agent: str, model: str, system: str, user: dict, schema: type[T],
             offline_answer: Callable[[], T]) -> T:
    """Ask the model for a JSON object that validates against `schema`."""
    messages = [
        {"role": "system", "content": system + "\n\nAnswer with one JSON object matching this schema:\n"
                                               + json.dumps(schema.model_json_schema())},
        {"role": "user", "content": json.dumps(user, default=str, ensure_ascii=False)},
    ]
    with tracing.span(f"{agent}.llm", input=messages, as_type="generation") as obs:
        if offline():
            result = offline_answer()
            _record_generation(obs, recorder, model, result.model_dump(mode="json"), 0, 0)
            return result
        response = _mistral().chat.complete(model=model, messages=messages, temperature=0.1, max_tokens=MAX_TOKENS,
                                            response_format={"type": "json_object"})
        result = schema.model_validate_json(_json_text(response.choices[0].message.content))
        _record_generation(obs, recorder, model, result.model_dump(mode="json"), *_usage(response))
        return result


def call_tool(recorder, agent: str, model: str, system: str, user: dict, tool: dict,
              offline_args: Callable[[], dict]) -> list[dict]:
    """Let the model call `tool` (function calling); return the argument dicts of every call it made."""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, default=str, ensure_ascii=False)},
    ]
    with tracing.span(f"{agent}.llm", input={"messages": messages, "tools": [tool]}, as_type="generation") as obs:
        if offline():
            calls = [offline_args()]
            _record_generation(obs, recorder, model, {"tool_calls": calls}, 0, 0)
            return calls
        response = _mistral().chat.complete(model=model, messages=messages, tools=[tool], tool_choice="any",
                                            temperature=0.1, max_tokens=MAX_TOKENS)
        calls = []
        for tool_call in response.choices[0].message.tool_calls or []:
            arguments = tool_call.function.arguments
            calls.append(json.loads(arguments) if isinstance(arguments, str) else dict(arguments))
        _record_generation(obs, recorder, model, {"tool_calls": calls}, *_usage(response))
        return calls
