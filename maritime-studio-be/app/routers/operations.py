"""Operations: system status, dashboard, live fleet, ports and the data explorer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, inspect, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Base, engine, get_db
from app.runtime import maritime_core as mc
from app.services import analytics, providers
from app.services.dataset import get_dataset
from app.services.seed import reference
from app.models import maritime as maritime_models

router = APIRouter(prefix="/api", tags=["operations"])
STARTED = datetime.now(timezone.utc)


def _db_info(db: Session) -> dict:
    url = engine.url
    dialect = engine.dialect.name
    try:
        version = db.scalar(text("select version()"))
    except Exception:
        version = None
    insp = inspect(engine)
    tables = sorted(insp.get_table_names())
    return {"engine": "PostgreSQL" if dialect == "postgresql" else dialect.capitalize(), "version": (version or "").split(" on ")[0], "database": url.database if dialect == "postgresql" else str(url.database or ""),
            "host": f"{url.host}:{url.port or 5432}" if url.host else "local file", "tables": len(tables), "connected": True}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"status": "ok", "uptime_s": int((datetime.now(timezone.utc) - STARTED).total_seconds()), "database": _db_info(db)["engine"]}


@router.get("/system")
def system(db: Session = Depends(get_db)):
    ds = get_dataset()
    return {"database": _db_info(db), "operations_data": {"ports": len(ds.t["ports"]), "berths": len(ds.t["berths"]), "vessels": len(ds.t["vessels"]), "voyages": len(ds.t["voyages"]),
                                                          "berth_bookings": len(ds.t["berth_bookings"]), "incidents": len(ds.t["incidents"])},
            "security": {"secrets_encrypted": True, "private_tool_hosts": settings.allow_private_tool_hosts, "cors_origins": [o.strip() for o in settings.cors_origins.split(",") if o.strip()]},
            "limits": {"max_tool_rounds": settings.max_tool_rounds, "llm_timeout_s": settings.llm_timeout_s}, "providers_supported": len(providers.CATALOG)}


@router.get("/dashboard")
def dashboard(days: int = Query(14, ge=1, le=90), db: Session = Depends(get_db)):
    return analytics.dashboard(db, days)


@router.get("/fleet")
def fleet():
    ds = get_dataset()
    now = mc.utcnow()
    return {"as_of": mc.iso(now), "vessels": ds.fleet(now), "ports": ds.port_summary(now)}


@router.get("/ports/{unlocode}")
def port_detail(unlocode: str, hours: int = Query(72, ge=6, le=168)):
    ds = get_dataset()
    port = ds.find_port(unlocode)
    if not port:
        raise HTTPException(404, "That port is not in the register.")
    now = mc.utcnow()
    info = mc.run_builtin(ds, "port_info", {"port": unlocode}, now)
    arrivals = mc.run_builtin(ds, "port_arrivals", {"port": unlocode, "hours_ahead": hours}, now)
    weather = mc.run_builtin(ds, "marine_weather", {"port": unlocode, "hours_ahead": 48}, now)
    return {"info": info, "arrivals": arrivals.get("arrivals", []), "weather": weather, "schedule": ds.berth_schedule(port, now, hours), "window_hours": hours, "as_of": mc.iso(now)}


@router.get("/vessels/{imo}")
def vessel_detail(imo: str):
    ds = get_dataset()
    now = mc.utcnow()
    v = ds.find_vessel(imo)
    if not v:
        raise HTTPException(404, "That vessel is not in the register.")
    return {"vessel": mc.run_builtin(ds, "vessel_lookup", {"vessel": imo}, now), "compliance": mc.run_builtin(ds, "compliance_screen", {"vessel": imo}, now),
            "eta": mc.run_builtin(ds, "predict_eta", {"vessel": imo}, now)}


# ---------------------------------------------------------------- data explorer
EXPLORER = {name: model for name, model in ((m.__tablename__, m) for m in Base.__subclasses__()) if model.__module__ == maritime_models.__name__}


@router.get("/data/tables")
def data_tables(db: Session = Depends(get_db)):
    return [{"name": n, "rows": db.scalar(select(func.count()).select_from(m)) or 0, "columns": [c.name for c in m.__table__.columns]} for n, m in sorted(EXPLORER.items())]


@router.get("/data/{table}")
def data_rows(table: str, q: str | None = None, limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    model = EXPLORER.get(table)
    if model is None:
        raise HTTPException(404, "Unknown table.")
    cols = list(model.__table__.columns)
    stmt = select(model)
    if q:
        from sqlalchemy import or_
        stmt = stmt.where(or_(*[cast(c, String).ilike(f"%{q}%") for c in cols if not str(c.type).startswith(("FLOAT", "BOOLEAN"))]))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = model.__table__.primary_key.columns.values()[0]
    rows = db.scalars(stmt.order_by(order).limit(limit).offset(offset))
    return {"table": table, "columns": [c.name for c in cols], "total": total, "rows": [{c.name: (v.isoformat() if isinstance(v := getattr(r, c.name), datetime) else v) for c in cols} for r in rows]}
