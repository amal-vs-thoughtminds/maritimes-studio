"""The maritime Dataset the built-in tools read, loaded from the database and cached briefly."""
from __future__ import annotations

import secrets
import threading
import time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import (Berth, BerthBooking, BunkerPrice, Incident, Port, PortResource, PortTariff, PscInspection, Vessel,
                        VesselCertificate, Voyage)
from app.runtime.maritime_core import Dataset

TTL_S = 20
_MODELS = {"ports": Port, "berths": Berth, "vessels": Vessel, "voyages": Voyage, "berth_bookings": BerthBooking, "port_resources": PortResource,
           "psc_inspections": PscInspection, "vessel_certificates": VesselCertificate, "port_tariffs": PortTariff, "bunker_prices": BunkerPrice, "incidents": Incident}
_cache: dict = {"ds": None, "at": 0.0}
_lock = threading.Lock()


def _sink(rec: dict) -> None:
    """Persist an incident logged by the incident_log tool; a clashing reference gets a suffix."""
    with SessionLocal() as db:
        for attempt in range(3):
            row = Incident(reference=rec["reference"], vessel_name=rec["vessel_name"], port_name=rec["port_name"], category=rec["category"], severity=rec["severity"],
                           description=rec["description"], status=rec["status"], reported_at=rec["reported_at"])
            db.add(row)
            try:
                db.commit()
                rec["id"] = row.id
                return
            except IntegrityError:
                db.rollback()
                rec["reference"] = f"{rec['reference'].rsplit('-', 1)[0]}-{secrets.randbelow(9000) + 1000}"


def _load() -> Dataset:
    with SessionLocal() as db:
        tables = {name: [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in db.scalars(select(model))] for name, model in _MODELS.items()}
    return Dataset(tables, incident_sink=_sink)


def get_dataset() -> Dataset:
    with _lock:
        if _cache["ds"] is None or time.monotonic() - _cache["at"] > TTL_S:
            _cache.update(ds=_load(), at=time.monotonic())
        return _cache["ds"]


def invalidate() -> None:
    with _lock:
        _cache.update(ds=None, at=0.0)
