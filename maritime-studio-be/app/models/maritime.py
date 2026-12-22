"""Maritime reference data: the operational database the built-in tools read from."""
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime


class Port(Base):
    __tablename__ = "ports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unlocode: Mapped[str] = mapped_column(String(5), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80), index=True)
    country: Mapped[str] = mapped_column(String(2))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    timezone: Mapped[str] = mapped_column(String(40), default="UTC")
    max_draft_m: Mapped[float] = mapped_column(Float)
    max_loa_m: Mapped[float] = mapped_column(Float)
    pilotage_compulsory: Mapped[bool] = mapped_column(Boolean, default=True)
    vts_channel: Mapped[str] = mapped_column(String(20), default="")
    working_hours: Mapped[str] = mapped_column(String(60), default="24/7")
    tide_range_m: Mapped[float] = mapped_column(Float, default=1.0)
    climate_wind_kn: Mapped[float] = mapped_column(Float, default=12.0)
    climate_wave_m: Mapped[float] = mapped_column(Float, default=1.0)
    season_amp: Mapped[float] = mapped_column(Float, default=0.2)
    limit_wind_kn: Mapped[float] = mapped_column(Float, default=30.0)
    limit_wave_m: Mapped[float] = mapped_column(Float, default=3.0)
    notes: Mapped[str] = mapped_column(Text, default="")


class Berth(Base):
    __tablename__ = "berths"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    port_id: Mapped[int] = mapped_column(ForeignKey("ports.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    terminal: Mapped[str] = mapped_column(String(80), default="")
    kind: Mapped[str] = mapped_column(String(20))  # container | bulk | tanker | general | ro-ro
    length_m: Mapped[float] = mapped_column(Float)
    depth_m: Mapped[float] = mapped_column(Float)
    cranes: Mapped[int] = mapped_column(Integer, default=0)


class Vessel(Base):
    __tablename__ = "vessels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    imo: Mapped[str] = mapped_column(String(7), unique=True, index=True)
    mmsi: Mapped[str] = mapped_column(String(9), index=True)
    name: Mapped[str] = mapped_column(String(80), index=True)
    type: Mapped[str] = mapped_column(String(20))  # container | bulk | tanker | general | ro-ro
    flag: Mapped[str] = mapped_column(String(2))
    loa_m: Mapped[float] = mapped_column(Float)
    beam_m: Mapped[float] = mapped_column(Float)
    draft_m: Mapped[float] = mapped_column(Float)
    gt: Mapped[int] = mapped_column(Integer)
    dwt: Mapped[int] = mapped_column(Integer)
    built_year: Mapped[int] = mapped_column(Integer)
    owner: Mapped[str] = mapped_column(String(120), default="")
    manager: Mapped[str] = mapped_column(String(120), default="")
    class_society: Mapped[str] = mapped_column(String(40), default="")
    design_speed_kn: Mapped[float] = mapped_column(Float)
    fuel_t_day: Mapped[float] = mapped_column(Float)  # main-engine consumption at design speed
    watchlist: Mapped[str] = mapped_column(String(160), default="")  # compliance note, if any


class Voyage(Base):
    __tablename__ = "voyages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vessel_id: Mapped[int] = mapped_column(ForeignKey("vessels.id", ondelete="CASCADE"), index=True)
    origin_port_id: Mapped[int] = mapped_column(ForeignKey("ports.id"))
    dest_port_id: Mapped[int] = mapped_column(ForeignKey("ports.id"), index=True)
    departed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    eta: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    speed_kn: Mapped[float] = mapped_column(Float)
    cargo: Mapped[str] = mapped_column(String(80), default="")
    laden: Mapped[bool] = mapped_column(Boolean, default=True)


class BerthBooking(Base):
    __tablename__ = "berth_bookings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    berth_id: Mapped[int] = mapped_column(ForeignKey("berths.id", ondelete="CASCADE"), index=True)
    vessel_id: Mapped[int | None] = mapped_column(ForeignKey("vessels.id", ondelete="SET NULL"), nullable=True)
    voyage_id: Mapped[int | None] = mapped_column(ForeignKey("voyages.id", ondelete="SET NULL"), nullable=True, index=True)
    vessel_name: Mapped[str] = mapped_column(String(80))
    etb: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    etd: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # confirmed | provisional


class PortResource(Base):
    __tablename__ = "port_resources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    port_id: Mapped[int] = mapped_column(ForeignKey("ports.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # tug | pilot | mooring
    name: Mapped[str] = mapped_column(String(80))
    capacity: Mapped[float | None] = mapped_column(Float, nullable=True)  # bollard pull (t) for tugs
    busy_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class PscInspection(Base):
    __tablename__ = "psc_inspections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vessel_id: Mapped[int] = mapped_column(ForeignKey("vessels.id", ondelete="CASCADE"), index=True)
    port_id: Mapped[int] = mapped_column(ForeignKey("ports.id"))
    inspected_on: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD
    regime: Mapped[str] = mapped_column(String(30), default="")
    deficiencies: Mapped[int] = mapped_column(Integer, default=0)
    detained: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")


class VesselCertificate(Base):
    __tablename__ = "vessel_certificates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vessel_id: Mapped[int] = mapped_column(ForeignKey("vessels.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    issuer: Mapped[str] = mapped_column(String(80), default="")
    issued_on: Mapped[str] = mapped_column(String(10))
    expires_on: Mapped[str] = mapped_column(String(10))


class PortTariff(Base):
    __tablename__ = "port_tariffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    port_id: Mapped[int] = mapped_column(ForeignKey("ports.id", ondelete="CASCADE"), index=True)
    item: Mapped[str] = mapped_column(String(60))
    basis: Mapped[str] = mapped_column(String(20))  # per_gt | per_gt_day | per_movement | per_tug_movement | flat
    rate_usd: Mapped[float] = mapped_column(Float)
    min_charge_usd: Mapped[float] = mapped_column(Float, default=0.0)


class BunkerPrice(Base):
    __tablename__ = "bunker_prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    port_id: Mapped[int] = mapped_column(ForeignKey("ports.id", ondelete="CASCADE"), index=True)
    fuel: Mapped[str] = mapped_column(String(10))  # VLSFO | MGO
    price_usd_t: Mapped[float] = mapped_column(Float)
    as_of: Mapped[datetime] = mapped_column(UTCDateTime)


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reference: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    vessel_name: Mapped[str] = mapped_column(String(80), index=True)
    port_name: Mapped[str] = mapped_column(String(80), default="")
    category: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10), default="minor")
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="logged")
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime)
