"""The one place that talks to OpenAI.

The loop depends only on `ModelClient`, so tests swap in a scripted fake: CI never needs
an API key and never spends money. `OpenAIModelClient` translates to and from OpenAI's
Responses API.

Settings (environment variables):
- OPENAI_API_KEY: required for the assistant to work at all.
- OPENAI_MODEL: defaults to DEFAULT_MODEL.
- OPENAI_REASONING_EFFORT: defaults to "low"; set it empty for a model without reasoning.
"""

import os
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

DEFAULT_MODEL = "gpt-5.4-mini"
DEFAULT_REASONING_EFFORT = "low"


class ModelError(Exception):
    """The model could not be reached or returned something unusable."""


@dataclass
class Usage:
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.cached_tokens + other.cached_tokens,
            self.output_tokens + other.output_tokens,
            self.reasoning_tokens + other.reasoning_tokens,
        )


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON text, exactly as the model wrote it


@dataclass
class ModelTurn:
    """One response from the model: either tool calls to run, or a final answer."""

    tool_calls: list[ToolCall] = field(default_factory=list)
    answer_json: str | None = None
    refusal: str | None = None
    # The response's own output items, passed back as input next round. Needed because
    # responses aren't stored on OpenAI's side (store=False).
    output_items: list[dict] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


class ModelClient(Protocol):
    model: str

    def respond(
        self,
        *,
        instructions: str,
        input_items: list[dict],
        tools: list[dict],
        answer_format: type[BaseModel],
    ) -> ModelTurn: ...


def answer_format_param(answer_format: type[BaseModel]) -> dict:
    """Structured outputs: the model's final message must match this JSON schema."""
    return {
        "type": "json_schema",
        "name": answer_format.__name__,
        "schema": answer_format.model_json_schema(),
        "strict": True,
    }


class OpenAIModelClient:
    def __init__(self, sdk_client, model: str, reasoning_effort: str | None):
        self._sdk = sdk_client
        self.model = model
        self._reasoning_effort = reasoning_effort or None

    @classmethod
    def from_environment(cls) -> "OpenAIModelClient | None":
        """None when no API key is set, so the endpoint can say the assistant is off."""
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            return None
        from openai import OpenAI

        return cls(
            OpenAI(api_key=api_key, timeout=60, max_retries=2),
            model=os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL,
            reasoning_effort=os.environ.get("OPENAI_REASONING_EFFORT", DEFAULT_REASONING_EFFORT),
        )

    def respond(self, *, instructions, input_items, tools, answer_format) -> ModelTurn:
        from openai import OpenAIError

        request = {
            "model": self.model,
            "instructions": instructions,
            "input": input_items,
            "tools": tools,
            "text": {"format": answer_format_param(answer_format)},
            "store": False,
        }
        if self._reasoning_effort:
            request["reasoning"] = {"effort": self._reasoning_effort}
            # With store=False, reasoning must travel with the conversation itself.
            request["include"] = ["reasoning.encrypted_content"]

        try:
            response = self._sdk.responses.create(**request)
        except OpenAIError as exc:
            raise ModelError(type(exc).__name__) from exc

        return _to_turn(response)


def _to_turn(response) -> ModelTurn:
    turn = ModelTurn(output_items=[item.to_dict() for item in response.output or []])
    for item in response.output or []:
        if item.type == "function_call":
            turn.tool_calls.append(ToolCall(item.call_id, item.name, item.arguments))
        elif item.type == "message":
            for part in item.content or []:
                if part.type == "output_text":
                    turn.answer_json = part.text
                elif part.type == "refusal":
                    turn.refusal = part.refusal

    usage = response.usage
    if usage is not None:
        input_details = getattr(usage, "input_tokens_details", None)
        output_details = getattr(usage, "output_tokens_details", None)
        turn.usage = Usage(
            input_tokens=usage.input_tokens or 0,
            cached_tokens=(getattr(input_details, "cached_tokens", 0) or 0),
            output_tokens=usage.output_tokens or 0,
            reasoning_tokens=(getattr(output_details, "reasoning_tokens", 0) or 0),
        )
    return turn
