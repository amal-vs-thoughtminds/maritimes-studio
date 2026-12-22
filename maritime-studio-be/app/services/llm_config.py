"""Resolve which model an agent runs on and turn it into a ready-to-call ModelConfig."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.models import LLMModel, Provider
from app.runtime.agent_runtime import ModelConfig
from app.services import providers


class ConfigError(Exception):
    """The agent cannot run yet (no model, missing credentials). `code` is stable, `message` is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def resolve(db: Session, model_id: str | None, require_ready: bool = True) -> tuple[LLMModel, Provider]:
    model = db.get(LLMModel, model_id) if model_id else None
    if model_id and (model is None or not model.enabled):
        model = None  # a deleted or disabled model falls back to the workspace default
    model = model or providers.default_model(db)
    if model is None:
        raise ConfigError("no_model", "No model is connected yet. Add a provider and a model under Models, then try again.")
    provider = db.get(Provider, model.provider_id)
    if provider is None:
        raise ConfigError("no_model", "The model's provider was removed. Pick another model for this agent.")
    if require_ready:
        ok, why = providers.readiness(provider)
        if not ok:
            raise ConfigError("no_key", why)
    return model, provider


def model_config(db: Session, model_id: str | None, temperature: float | None, max_tokens: int | None) -> tuple[ModelConfig, LLMModel, Provider]:
    model, provider = resolve(db, model_id)
    cfg = providers.build_model_config(provider, model, temperature, max_tokens, timeout_s=settings.llm_timeout_s)
    return cfg, model, provider
