"""Request and response models for the studio API."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ providers and models
class ProviderIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str
    credentials: dict[str, str] = Field(default_factory=dict)
    models: list[str] = Field(default_factory=list, description="Model ids to register together with the provider")


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    credentials: dict[str, str] | None = None


class ProviderOut(BaseModel):
    id: str
    name: str
    type: str
    label: str
    credentials: dict[str, Any]
    status: str
    last_error: str | None
    last_tested_at: datetime | None
    created_at: datetime
    model_count: int


class ModelIn(BaseModel):
    provider_id: str
    model_id: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=160)
    description: str = ""
    context_window: int | None = Field(default=None, ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1)
    supports_tools: bool | None = None
    cost_in: float | None = Field(default=None, ge=0)
    cost_out: float | None = Field(default=None, ge=0)
    enabled: bool = True
    is_default: bool = False


class ModelUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    description: str | None = None
    context_window: int | None = Field(default=None, ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1)
    supports_tools: bool | None = None
    cost_in: float | None = Field(default=None, ge=0)
    cost_out: float | None = Field(default=None, ge=0)
    enabled: bool | None = None


class ModelOut(BaseModel):
    id: str
    provider_id: str
    provider_name: str
    provider_type: str
    provider_label: str
    provider_status: str
    model_id: str
    litellm_model: str
    name: str
    description: str
    context_window: int | None
    max_output_tokens: int | None
    supports_tools: bool
    cost_in: float | None
    cost_out: float | None
    enabled: bool
    is_default: bool
    agents_using: int


class ModelDetectIn(BaseModel):
    provider_id: str
    model_id: str


class TestOut(BaseModel):
    ok: bool
    message: str
    code: str = ""
    detail: str = ""
    latency_ms: int | None = None


class TestModelIn(BaseModel):
    model_id: str | None = None


# ------------------------------------------------------------------ tools
class ToolIn(BaseModel):
    key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(default="Custom", max_length=60)
    description: str = Field(min_length=10, max_length=2000)
    parameters: dict = Field(default_factory=lambda: {"type": "object", "properties": {}, "required": []})
    config: dict = Field(default_factory=dict)
    enabled: bool = True


class ToolUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, min_length=10, max_length=2000)
    parameters: dict | None = None
    config: dict | None = None
    enabled: bool | None = None


class ToolOut(BaseModel):
    id: str
    key: str
    name: str
    kind: str
    category: str
    description: str
    parameters: dict
    config: dict
    enabled: bool
    agents_using: int
    created_at: datetime


class ToolTestIn(BaseModel):
    args: dict = Field(default_factory=dict)
    config: dict | None = Field(default=None, description="Try an unsaved configuration")
    parameters: dict | None = None


class CurlIn(BaseModel):
    command: str = Field(min_length=8, max_length=8000)


# ------------------------------------------------------------------ guardrails
class GuardrailIn(BaseModel):
    key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    type: str
    stages: list[str] = Field(default_factory=list)
    action: str = "block"
    config: dict = Field(default_factory=dict)
    enabled: bool = True


class GuardrailUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    description: str | None = None
    stages: list[str] | None = None
    action: str | None = None
    config: dict | None = None
    enabled: bool | None = None


class GuardrailOut(ORM):
    id: str
    key: str
    name: str
    description: str
    type: str
    stages: list
    action: str
    config: dict
    enabled: bool
    builtin: bool
    agents_using: int = 0


class GuardrailTryIn(BaseModel):
    text: str = Field(max_length=20000)
    stage: str = "input"
    guardrail: GuardrailIn | None = None


# ------------------------------------------------------------------ knowledge
class KnowledgeBaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""


class DocIn(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1, max_length=400_000)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=4, ge=1, le=10)


# ------------------------------------------------------------------ agents
class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    category: str = Field(default="General", max_length=60)
    icon: str = Field(default="bot", max_length=30)
    instructions: str = Field(default="", max_length=30000)
    model_id: str | None = None
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=200000)
    tools: list[str] = Field(default_factory=list)
    guardrails: list[str] = Field(default_factory=list)
    knowledge_ids: list[str] = Field(default_factory=list)
    starters: list[str] = Field(default_factory=list, max_length=6)


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    category: str | None = Field(default=None, max_length=60)
    icon: str | None = Field(default=None, max_length=30)
    instructions: str | None = Field(default=None, max_length=30000)
    model_id: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=200000)
    tools: list[str] | None = None
    guardrails: list[str] | None = None
    knowledge_ids: list[str] | None = None
    starters: list[str] | None = Field(default=None, max_length=6)
    clear_model: bool = False


class FromTemplateIn(BaseModel):
    template_id: str
    name: str | None = None


class PublishIn(BaseModel):
    note: str = Field(default="", max_length=500)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    session_id: str | None = None


class EvalCaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=8000)
    expect: dict = Field(default_factory=dict)


class EvalCaseOut(ORM):
    id: str
    agent_id: str
    name: str
    prompt: str
    expect: dict
    created_at: datetime


class EvalRunOut(ORM):
    id: str
    agent_id: str
    status: str
    model_label: str
    total: int
    passed: int
    duration_ms: int
    results: list
    created_at: datetime


class RunSummary(ORM):
    id: str
    agent_id: str | None
    agent_name: str
    source: str
    status: str
    model_label: str
    provider_type: str
    input: str
    output: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    tool_count: int
    guardrail_count: int
    error: str | None
    created_at: datetime


class RunDetail(RunSummary):
    trace: list
    session_id: str | None
