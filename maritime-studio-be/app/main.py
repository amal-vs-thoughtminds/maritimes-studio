"""Acqua Forge (maritime agent studio) API."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app import models  # noqa: F401  (registers the tables)
from app.config import settings
from app.db import Base, SessionLocal, engine
from app.routers import agents, knowledge, operations, registry
from app.services import dataset, providers, toolbox
from app.services.seed import acquaminds, reference, workspace

log = logging.getLogger("studio")
ROLL_EVERY_S = 3600


def wait_for_database(attempts: int = 30) -> None:
    for i in range(attempts):
        try:
            with engine.connect() as c:
                c.execute(text("select 1"))
            return
        except Exception as e:
            if i == attempts - 1:
                raise
            log.warning("Waiting for the database (%s)", type(e).__name__)
            time.sleep(1.5)


def _environment() -> dict[str, str]:
    """Provider keys from the environment, or from .env when the API runs outside Docker (compose passes .env itself)."""
    from dotenv import dotenv_values  # installed with pydantic-settings
    return {**{k: v for k, v in dotenv_values(".env").items() if v}, **os.environ}


def bootstrap() -> None:
    wait_for_database()
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if settings.seed_reference_data:
            created = reference.ensure_reference(db)
            log.info("Operational register %s", "created" if created else "found")
            reference.roll(db)
        toolbox.sync_builtin_tools(db)
        workspace.ensure_guardrails_and_tools(db)
        acquaminds.ensure_guardrails(db)
        added = providers.bootstrap_from_env(db, _environment())  # first, so the seeded history uses the models connected
        if added:
            log.info("Registered model providers from the environment: %s", ", ".join(added))
        if settings.seed_workspace:
            workspace.ensure_workspace(db)
            if acquaminds.ensure(db):
                log.info("Created the AcquaMinds agents: Nova, Helm, Echo, Compass, Beacon, Tide and Gateway")
    dataset.invalidate()


async def roll_forever() -> None:
    while True:
        await asyncio.sleep(ROLL_EVERY_S)
        try:
            def work():
                with SessionLocal() as db:
                    reference.roll(db)
                dataset.invalidate()
            await asyncio.to_thread(work)
        except Exception:
            log.exception("Hourly update of the operational register failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await asyncio.to_thread(bootstrap)
    task = asyncio.create_task(roll_forever()) if settings.seed_reference_data else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Acqua Forge API", version="1.0.0", lifespan=lifespan,
              description="Build, govern and ship maritime AI agents. Bring any model: OpenAI, Gemini, Claude, Mistral, Azure, Bedrock, Ollama or any compatible endpoint.")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()], allow_methods=["*"], allow_headers=["*"])
for r in (operations.router, registry.router, agents.router, knowledge.router):
    app.include_router(r)
