"""Maritime Agent Studio API."""
from __future__ import annotations

import asyncio
import logging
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
from app.services.seed import reference, workspace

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
        if settings.seed_workspace:
            workspace.ensure_workspace(db)
        added = providers.bootstrap_from_env(db)
        if added:
            log.info("Registered model providers from the environment: %s", ", ".join(added))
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


app = FastAPI(title="Maritime Agent Studio API", version="1.0.0", lifespan=lifespan,
              description="Build, govern and ship maritime AI agents. Bring any model: OpenAI, Gemini, Claude, Mistral, Azure, Bedrock, Ollama or any compatible endpoint.")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()], allow_methods=["*"], allow_headers=["*"])
for r in (operations.router, registry.router, agents.router, knowledge.router):
    app.include_router(r)
