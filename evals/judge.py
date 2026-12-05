"""LLM-as-judge: a small Mistral model rates a run's answer from 1 to 5."""
import json

from pydantic import BaseModel, Field

from agents import llm
from common import config

CRITERIA = (
    "1. The explanation is clear and simple.\n"
    "2. A forecast range is shown, not a single number.\n"
    "3. Both the q90 option and the median (q50) option are present.\n"
    "4. The trade-off between the two is stated.\n"
    "5. Would a transport operator sign off on this as written?"
)
SYSTEM = (
    "You review answers produced by a crowd-forecast assistant for Paris metro stations. "
    "Rate the answer from 1 (poor) to 5 (excellent) on these criteria, then give one overall score "
    "and one short reason.\n" + CRITERIA +
    "\nFor traveler answers, the two options are the median and q90 crowd levels of each ranked route. "
    "Answer with one JSON object: {\"score\": <int 1-5>, \"reason\": \"<one sentence>\"}."
)


class Verdict(BaseModel):
    score: int = Field(ge=1, le=5)
    reason: str


def judge(side: str, situation: str, answer) -> tuple[Verdict, float]:
    """Return the verdict and its cost in USD."""
    model = config.MISTRAL_SMALL_MODEL
    if isinstance(answer, list):
        payload = [item.model_dump(mode="json", by_alias=True) for item in answer]
    else:
        payload = answer.model_dump(mode="json", by_alias=True)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps({"side": side, "situation": situation, "answer": payload},
                                                       ensure_ascii=False, default=str)}]
    response = llm._mistral().chat.complete(model=model, messages=messages, temperature=0, max_tokens=500,
                                            response_format={"type": "json_object"})
    verdict = Verdict.model_validate_json(llm._json_text(response.choices[0].message.content))
    tokens_in, tokens_out, _ = llm._usage(response)
    price_in, price_out = llm.price(model)
    return verdict, (tokens_in * price_in + tokens_out * price_out) / 1e6
