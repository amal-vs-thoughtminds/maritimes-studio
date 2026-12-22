"""Agent versions: publishing freezes the configuration; any version can be restored into the draft."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Agent, AgentVersion

FIELDS = ("name", "description", "category", "icon", "instructions", "model_id", "temperature", "max_tokens", "tools", "guardrails", "knowledge_ids", "starters")


def snapshot(a: Agent) -> dict:
    return {f: (list(getattr(a, f)) if isinstance(getattr(a, f), list) else getattr(a, f)) for f in FIELDS}


def changed_fields(old: dict, new: dict) -> list[str]:
    return [f for f in FIELDS if old.get(f) != new.get(f)]


def publish(db: Session, a: Agent, note: str = "") -> AgentVersion:
    last = db.scalar(select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == a.id)) or 0
    v = AgentVersion(agent_id=a.id, version=last + 1, note=note.strip(), snapshot=snapshot(a))
    db.add(v)
    a.status, a.published_version = "published", v.version
    db.commit()
    return v


def get_version(db: Session, agent_id: str, version: int) -> AgentVersion | None:
    return db.scalar(select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version))


def restore(db: Session, a: Agent, version: int) -> Agent:
    v = get_version(db, a.id, version)
    if v is None:
        raise LookupError(f"Version {version} does not exist.")
    for f in FIELDS:
        if f in v.snapshot:
            setattr(a, f, v.snapshot[f])
    a.status = "draft"
    db.commit()
    return a


def has_unpublished_changes(db: Session, a: Agent) -> bool:
    if a.published_version is None:
        return True
    v = get_version(db, a.id, a.published_version)
    return v is None or bool(changed_fields(v.snapshot, snapshot(a)))
