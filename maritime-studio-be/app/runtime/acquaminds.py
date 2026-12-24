"""AcquaMinds port operations for the Port of Barcelona, and the tools of the AcquaMinds agents.

Seven agents share port control's work: Nova plans the berths, Helm dispatches the crews, Echo handles the
ships' messages, Compass watches the traffic, Beacon looks after safety, Tide runs the services desk and
Gateway the gate and the trucks. Their tools read one picture of the port: its berths, the ships' calls, the
tugs, pilots and cranes, the messages, services, incidents, containers and trucks.

Standard library only, like the rest of the runtime, so an exported agent runs exactly these tools. The
picture follows the clock: each berth keeps its own rhythm of calls, and every call brings its ship, crews,
messages, services and loads, worked out the same way for the same moment, so a conversation always sees
one consistent port. Times are the port's local time (Europe/Madrid).
"""
from __future__ import annotations

import hashlib
import math
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from . import maritime_core as mc

UTC = timezone.utc
H = timedelta(hours=1)
MIN = timedelta(minutes=1)
EPOCH = datetime(2026, 1, 5, tzinfo=UTC)  # every berth's rhythm of calls counts from here
PORT_NAME = "Port of Barcelona"
CONTROL = "Barcelona Port Control"
PASSAGE = H  # from the anchorage to the berth, with the pilot aboard and the tugs fast
TURNAROUND = timedelta(minutes=90)  # between a ship leaving a berth and the next one berthing there
UKC_M = 1.0  # under-keel clearance added to the draft when matching a berth's depth
WEATHER_PORT = {"id": 41, "name": PORT_NAME, "lat": 41.35, "lon": 2.17, "season_amp": 0.35, "climate_wind_kn": 11.0,
                "climate_wave_m": 0.8, "tide_range_m": 0.3, "limit_wind_kn": 32.0, "limit_wave_m": 2.5}
BIG_SHIP_LOA_M, BIG_SHIP_WIND_KN = 300.0, 25.0  # ships of 300 m and more berth only below this wind
AUTO_APPROVE = False  # the Port Authority's setting: the agents propose, a person approves


class ToolError(mc.ToolError):
    pass


# --------------------------------------------------------------------------- determinism and time
def _u(*keys: object) -> float:
    """A stable number in [0, 1) for these keys: the same keys always give the same number."""
    digest = hashlib.blake2b("|".join(map(str, keys)).encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") / 2**64


def _between(lo: float, hi: float, *keys: object) -> float:
    return lo + (hi - lo) * _u(*keys)


def _pick(seq, *keys: object):
    return seq[int(_u(*keys) * len(seq)) % len(seq)]


def _offset(t: datetime) -> timedelta:
    """Europe/Madrid: CEST (UTC+2) from the last Sunday of March to the last Sunday of October, else CET."""
    def last_sunday(month: int) -> datetime:
        d = datetime(t.year, month, 31, 1, tzinfo=UTC)
        return d - timedelta(days=(d.weekday() + 1) % 7)
    return timedelta(hours=2) if last_sunday(3) <= t < last_sunday(10) else timedelta(hours=1)


def lt(t: datetime | None) -> str | None:
    """A moment in port local time, e.g. 2026-12-23 14:30."""
    return (t + _offset(t)).strftime("%Y-%m-%d %H:%M") if t else None


def hm(t: datetime) -> str:
    return (t + _offset(t)).strftime("%H:%M")


def zone(t: datetime) -> str:
    return "CEST (UTC+2)" if _offset(t) == timedelta(hours=2) else "CET (UTC+1)"


def _local_hour(t: datetime) -> float:
    loc = t + _offset(t)
    return loc.hour + loc.minute / 60


def _mins(td: timedelta) -> int:
    return int(round(td.total_seconds() / 60))


def _dur(td: timedelta) -> str:
    m = abs(_mins(td))
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60:02d} min" if m % 60 else "")


def _ago(now: datetime, t: datetime) -> str:
    return "just now" if abs(_mins(now - t)) < 1 else (f"{_dur(now - t)} ago" if t <= now else f"in {_dur(t - now)}")


def parse_time(v: Any, now: datetime) -> datetime | None:
    """Port local time from the model: '2026-12-23 14:30', '14:30', 'tomorrow 07:00', or ISO 8601 with a zone."""
    if v in (None, ""):
        return None
    s = str(v).strip()
    m = re.fullmatch(r"(?:(today|tomorrow)\s+)?(\d{1,2})[:h.](\d{2})", s, re.I)
    if m:
        hour, minute = int(m[2]), int(m[3])
        if hour > 23 or minute > 59:
            raise ToolError(f"'{v}' is not a time of day.")
        loc_now = now + _offset(now)
        day = loc_now.date() + timedelta(days=1 if (m[1] or "").lower() == "tomorrow" else 0)
        wall = datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)
        if not m[1] and wall < loc_now - 2 * H:
            wall += timedelta(days=1)
        return wall - _offset(now)
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ToolError(f"Unrecognised time '{v}'. Use port local time, e.g. 2026-12-23 14:30 or 14:30.")
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
        return d - _offset(d)
    return d.astimezone(UTC)


def _floor(t: datetime, step: timedelta) -> datetime:
    return EPOCH + ((t - EPOCH) // step) * step


# --------------------------------------------------------------------------- geometry
def _dist_nm(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(min(1.0, h)))


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def _toward(p: tuple[float, float], bearing: float, nm: float) -> tuple[float, float]:
    lat1, lon1 = map(math.radians, p)
    b, d = math.radians(bearing), nm / 3440.065
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(b))
    lon2 = lon1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2))
    return round(math.degrees(lat2), 5), round(math.degrees(lon2), 5)


def _along(points: list[tuple[float, float]], f: float) -> tuple[float, float, float]:
    """The point a fraction f of the way along a line of points, and the course there."""
    legs = [(_dist_nm(a, b), a, b) for a, b in zip(points, points[1:])]
    goal = max(0.0, min(1.0, f)) * sum(d for d, _, _ in legs)
    for d, a, b in legs:
        if goal <= d or (d, a, b) == legs[-1]:
            k = goal / d if d else 0.0
            return round(a[0] + (b[0] - a[0]) * k, 5), round(a[1] + (b[1] - a[1]) * k, 5), round(_bearing(a, b))
        goal -= d
    return points[-1][0], points[-1][1], 0


ANCHORAGE_SW = (41.3300, 2.2030)  # the south-west spot of the anchorage: 5 rows by 4 columns, 600 m apart
ENTRANCES = {"north": (41.3530, 2.1930), "south": (41.3170, 2.1690)}
OFFING = {"north": (41.3600, 2.2010), "south": (41.3115, 2.1780)}  # just outside each entrance
PILOT_STATION = (41.3452, 2.1652)
TUG_BASE = (41.3462, 2.1585)
# Which way ships come from and go to, by port (bearing from Barcelona, degrees).
_DIRECTION = {
    "Marseille": 60, "Marseille-Fos": 60, "Genoa": 65, "Savona": 65, "La Spezia": 70, "Livorno": 75, "Monaco": 62,
    "Civitavecchia": 85, "Gioia Tauro": 105, "Piraeus": 100, "Haifa": 100, "Port Said": 105, "Constanța": 95,
    "Palermo": 110, "Porto Torres": 95, "Ravenna": 85, "Palma": 150, "Mahón": 130, "Algiers": 175, "Oran": 195,
    "Tunis": 135, "Valencia": 215, "Castellón": 215, "Sagunto": 215, "Cartagena": 215, "Tarragona": 230,
    "Algeciras": 220, "Tanger Med": 220, "Málaga": 220, "Carboneras": 218, "Huelva": 222, "Sines": 225,
    "Lisbon": 225, "Las Palmas": 222, "Dakar": 222, "Conakry": 222, "Lagos": 222, "Abidjan": 222, "Bilbao": 225,
    "Gijón": 225, "Rotterdam": 225, "Zeebrugge": 225, "Ras Laffan": 105,
}


# --------------------------------------------------------------------------- the port: berths, crews, gate
@dataclass(frozen=True)
class Berth:
    code: str
    name: str
    terminal: str
    kind: str  # container | cruise | ro-ro | bulk | tanker | general cargo
    max_loa_m: float
    depth_m: float
    lat: float
    lon: float
    entrance: str  # north (Port Vell) or south (main channel)
    rhythm: str  # "daily": one call a day (cruise); "cycle": a call every cycle_h hours
    cycle_h: float = 24.0
    phase_h: float = 0.0
    window: tuple[float, float, float, float] = (7.0, 7.75, 17.0, 17.75)  # daily: berthing from-to, leaving from-to (local hours)
    cranes: tuple[str, ...] = ()
    pool: tuple[str, ...] = ()

    @property
    def pos(self) -> tuple[float, float]:
        return self.lat, self.lon


@dataclass(frozen=True)
class Tug:
    code: str
    name: str
    company: str
    pull_t: float
    power_bhp: int
    propulsion: str


@dataclass(frozen=True)
class Pilot:
    code: str
    name: str
    certificates: tuple[str, ...]
    shift: str  # A: 06:00-18:00, B: 18:00-06:00 (local)


@dataclass(frozen=True)
class Crane:
    code: str
    name: str
    terminal: str
    type: str
    capacity_t: int


BOLUDA, SAR = "Boluda Towage Barcelona", "SAR Marine Towage Services"
TUGS = (
    Tug("tug-1", "Poseidon", BOLUDA, 65, 4800, "ASD"), Tug("tug-2", "Neptune", SAR, 60, 4500, "ASD"),
    Tug("tug-3", "Triton", BOLUDA, 55, 4100, "ASD"), Tug("tug-4", "Meridian", SAR, 70, 5300, "ASD"),
    Tug("tug-5", "Aegis", BOLUDA, 50, 3800, "Voith Schneider"), Tug("tug-6", "Orion", SAR, 62, 4600, "ASD"),
    Tug("tug-7", "Atlas", BOLUDA, 68, 5000, "ASD"), Tug("tug-8", "Helios", SAR, 58, 4300, "ASD"),
    Tug("tug-9", "Tramuntana", BOLUDA, 72, 5400, "ASD"), Tug("tug-10", "Llevant", SAR, 62, 4600, "Voith Schneider"),
    Tug("tug-11", "Garbí", BOLUDA, 70, 5300, "ASD"), Tug("tug-12", "Mestral", SAR, 66, 5000, "ASD"),
    Tug("tug-13", "Xaloc", BOLUDA, 64, 4800, "ASD"), Tug("tug-14", "Gregal", SAR, 72, 5400, "ASD"),
)
PILOTS = (
    Pilot("pilot-1", "Capt. Marina Solà", ("Deep Draft", "Standard"), "A"),
    Pilot("pilot-2", "Capt. Jordi Vives", ("LNG/Hazmat", "Deep Draft", "Standard"), "B"),
    Pilot("pilot-3", "Capt. Laura Bosch", ("Cruise", "Standard"), "A"),
    Pilot("pilot-4", "Capt. Pau Ferrer", ("Standard",), "A"),
    Pilot("pilot-5", "Capt. Nuria Camps", ("Deep Draft", "Standard"), "B"),
    Pilot("pilot-6", "Capt. Rodriguez", ("Deep Draft", "LNG/Hazmat", "Cruise", "Standard"), "B"),
    Pilot("pilot-7", "Capt. Roca", ("Deep Draft", "LNG/Hazmat", "Cruise", "Standard"), "A"),
)
BEST = "BEST Container Terminal"
CRANES = (
    Crane("crane-1", "Liebherr LHM 550", BEST, "Mobile harbour crane", 100),
    Crane("crane-2", "ZPMC Super Post-Panamax #2", BEST, "Ship-to-shore gantry", 65),
    Crane("crane-3", "Gottwald HMK 8410", "North Dock Bulk Terminal", "Mobile harbour crane", 120),
    Crane("crane-4", "ZPMC Super Post-Panamax #4", BEST, "Ship-to-shore gantry", 65),
    Crane("crane-5", "Fantuzzi Reggiane MHC-200", "South General Cargo Terminal", "Mobile harbour crane", 80),
    Crane("crane-6", "ZPMC Super Post-Panamax #6", BEST, "Ship-to-shore gantry", 65),
    Crane("crane-7", "ZPMC Super Post-Panamax #7", BEST, "Ship-to-shore gantry", 65),
    Crane("crane-8", "ZPMC Super Post-Panamax #8", BEST, "Ship-to-shore gantry", 65),
    Crane("crane-9", "Liebherr LHM 420", "Portcemen Bulk Terminal", "Mobile harbour crane", 124),
)
TUG_BY = {t.code: t for t in TUGS}
PILOT_BY = {p.code: p for p in PILOTS}
CRANE_BY = {c.code: c for c in CRANES}
SHIFTS = {"A": (6.0, 18.0), "B": (18.0, 6.0)}
AGENCIES = ("Catalonia Shipping Agency", "Mediterranean Shipping Agency")
CONTRACTS = {  # the line's towage contract: its company's tugs first, when free
    "MSC": SAR, "MSC Cruises": SAR, "Grimaldi Lines": SAR, "Costa Crociere": SAR, "Baleària": SAR, "Bergé Marítima": SAR,
    "Maersk Line": BOLUDA, "CMA CGM": BOLUDA, "Evergreen Marine": BOLUDA, "Hapag-Lloyd": BOLUDA, "Ibaizabal Tankers": BOLUDA,
    "Enagás LNG Shipping": BOLUDA, "COSCO Shipping": BOLUDA, "Ocean Network Express": BOLUDA,
}
# Planned out of service: (equipment, label, reason, every n days, from day, for n days). A berth closes on a weekday instead.
MAINTENANCE = (("tug-5", "Aegis", "Engine overhaul at the tug base", 30, 0, 12),
               ("crane-4", "ZPMC Super Post-Panamax #4", "Hoist rope change", 9, 4, 1))
BERTH_CLOSURES = {"PONENT-B": (1, 8.0, 16.0, "Fender repair")}  # weekday (Tuesday), local from, to, reason

# Trucks: (number plate, driver)
TRUCK_COMPANIES = {
    "Llobregat Haulage": (("4821 KRT", "Pere Soler"), ("5096 LBN", "Núria Vila"), ("7713 LMC", "Marc Ferrer"),
                          ("2280 KZP", "Aina Roig"), ("9034 MDF", "Joan Pons"), ("6157 LGH", "Laura Mas")),
    "Vallès Trucking": (("3100 JVT", "Jordi Casals"), ("3237 JVT", "Montse Riba"), ("3374 JVT", "Xavier Puig"),
                        ("3511 JVT", "Sílvia Torres"), ("3648 JVT", "Oriol Serra"), ("3785 JVT", "Carla Font"),
                        ("3922 JVT", "Albert Grau"), ("4059 JVT", "Marta Pujol"), ("4196 JVT", "David Rovira"),
                        ("4333 JVT", "Elena Prat"), ("4470 JVT", "Pau Camps"), ("4607 JVT", "Irene Sala")),
}
DESTINATIONS = (("Zona Franca warehouse", 13, 6), ("Martorell car plant", 30, 32), ("Sabadell distribution centre", 34, 28),
                ("Port of Tarragona", 60, 98), ("Girona distribution centre", 64, 102), ("Zaragoza dry port", 165, 296))  # minutes, km
SLOT = timedelta(minutes=30)
TRUCKS_PER_SLOT = 4  # at the BEST terminal gate
GATE_STEPS = ("At the gate", "Containers checked", "Loaded and locked")
OWNER_CODES = {"MSC": "MSCU", "Maersk Line": "MAEU", "CMA CGM": "CMAU", "Evergreen Marine": "EGHU", "Hapag-Lloyd": "HLXU",
               "Ocean Network Express": "ONEU", "COSCO Shipping": "CSNU", "ZIM": "ZIMU", "Bergé Marítima": "BRGU",
               "Boluda Lines": "BOLU", "X-Press Feeders": "XPFU", "OPDR": "OPDU"}

# --------------------------------------------------------------------------- the ships
CONTAINER, CRUISE, RORO, BULK, TANKER, LNG, GENERAL = "container", "cruise", "ro-ro", "bulk", "tanker", "lng", "general cargo"
FITS = {CONTAINER: (CONTAINER,), CRUISE: (CRUISE,), RORO: (RORO,), BULK: (BULK,), TANKER: (TANKER,), LNG: (TANKER,), GENERAL: (GENERAL, BULK)}
HAZARDOUS = {TANKER, LNG}
SPEED_KN = {CONTAINER: 15.0, CRUISE: 14.0, RORO: 16.0, BULK: 11.0, TANKER: 12.0, LNG: 14.0, GENERAL: 11.0}
_BEAM = {CONTAINER: 0.137, CRUISE: 0.118, RORO: 0.15, BULK: 0.146, TANKER: 0.175, LNG: 0.16, GENERAL: 0.16}
_DWT = {CONTAINER: 1.05, CRUISE: 0.1, RORO: 0.38, BULK: 1.75, TANKER: 1.62, LNG: 0.86, GENERAL: 1.45}
_MID = {"ES": "224", "IT": "247", "MT": "248", "PA": "352", "LR": "636", "MH": "538", "DK": "219", "FR": "228", "DE": "211",
        "HK": "477", "SG": "563", "IL": "428", "NO": "257", "PT": "263", "GR": "240", "BS": "311"}
FLAGS = {"ES": "Spain", "IT": "Italy", "MT": "Malta", "PA": "Panama", "LR": "Liberia", "MH": "Marshall Islands", "DK": "Denmark",
         "FR": "France", "DE": "Germany", "HK": "Hong Kong", "SG": "Singapore", "IL": "Israel", "NO": "Norway", "PT": "Portugal",
         "GR": "Greece", "BS": "Bahamas"}
LANGUAGES = {"en": "English", "es": "Spanish", "it": "Italian"}


@dataclass(frozen=True)
class Ship:
    name: str
    type: str
    operator: str
    flag: str
    cargo: str
    loa: float
    draft: float
    gt: int
    built: int
    lang: str
    size: int  # container: TEU capacity; cruise: passengers; other ships: 0
    prev: str
    next: str
    known_imo: str = ""

    @property
    def imo(self) -> str:
        if self.known_imo:
            return self.known_imo
        base = str(910000 + int(_u(self.name, "imo") * 69999))
        return base + str(sum(int(d) * w for d, w in zip(base, (7, 6, 5, 4, 3, 2))) % 10)

    @property
    def mmsi(self) -> str:
        return _MID.get(self.flag, "224") + str(100000 + int(_u(self.name, "mmsi") * 899999))

    @property
    def beam(self) -> float:
        return round(self.loa * _BEAM[self.type], 1)

    @property
    def dwt(self) -> int:
        return int(round(self.gt * _DWT[self.type], -2))

    @property
    def hazardous(self) -> bool:
        return self.type in HAZARDOUS

    @property
    def towage_contract(self) -> str | None:
        return CONTRACTS.get(self.operator)

    @property
    def agency(self) -> str:
        return AGENCIES[1] if self.operator in ("MSC", "MSC Cruises") else _pick(AGENCIES, self.operator, "agency")

    def particulars(self) -> dict:
        out = {"name": self.name, "imo": self.imo, "mmsi": self.mmsi, "type": self.type, "operator": self.operator,
               "flag": FLAGS.get(self.flag, self.flag), "built": self.built, "loa_m": self.loa, "beam_m": self.beam,
               "arrival_draft_m": self.draft, "gross_tonnage": self.gt, "deadweight_t": self.dwt, "cargo": self.cargo,
               "hazardous_cargo": self.hazardous, "agency": self.agency, "previous_port": self.prev, "next_port": self.next,
               "master_language": LANGUAGES[self.lang]}
        if self.type == CONTAINER:
            out["teu_capacity"] = self.size
        if self.type == CRUISE:
            out["passengers"] = self.size
        return out


_S = Ship
SHIPS: tuple[Ship, ...] = (
    # BEST Container Terminal, Moll Adossat (deep berth): the big ships
    _S("EVER ONWARDS", CONTAINER, "Evergreen Marine", "LR", "Containers", 366, 15.8, 152000, 2021, "en", 15000, "Valencia", "Genoa", "9890123"),
    _S("MSC BARCELONA", CONTAINER, "MSC", "PA", "Containers", 366, 14.2, 141000, 2018, "en", 14000, "Algeciras", "Gioia Tauro", "9705217"),
    _S("CMA CGM MARSEILLE", CONTAINER, "CMA CGM", "FR", "Containers", 366, 15.5, 150000, 2020, "en", 15000, "Marseille-Fos", "Valencia"),
    _S("COSCO VALENCIA", CONTAINER, "COSCO Shipping", "HK", "Containers", 366, 15.2, 141000, 2019, "en", 14500, "Piraeus", "Valencia"),
    _S("HAPAG ALGECIRAS", CONTAINER, "Hapag-Lloyd", "DE", "Containers", 368, 15.5, 142000, 2019, "en", 15200, "Tanger Med", "Genoa"),
    _S("ONE HARMONY", CONTAINER, "Ocean Network Express", "SG", "Containers", 364, 15.0, 146000, 2018, "en", 14000, "Port Said", "Valencia"),
    _S("MAERSK CATALONIA", CONTAINER, "Maersk Line", "DK", "Containers", 347, 15.0, 98000, 2017, "en", 9600, "Algeciras", "Marseille-Fos"),
    _S("ZIM BARCELONA", CONTAINER, "ZIM", "IL", "Containers", 335, 14.5, 115000, 2021, "en", 10000, "Haifa", "Valencia"),
    _S("MSC LLOBREGAT", CONTAINER, "MSC", "LR", "Containers", 366, 15.0, 152000, 2022, "en", 15000, "Sines", "Livorno"),
    _S("MAERSK MONTSENY", CONTAINER, "Maersk Line", "SG", "Containers", 334, 14.8, 110000, 2020, "en", 11000, "Tanger Med", "Genoa"),
    # BEST Container Terminal, West Quay
    _S("MEDITERRANEAN EXPRESS", CONTAINER, "Bergé Marítima", "PT", "Containers", 260, 12.5, 54000, 2014, "en", 4800, "Valencia", "Genoa"),
    _S("BOLUDA HORIZON", CONTAINER, "Boluda Lines", "ES", "Containers", 180, 9.8, 18000, 2013, "es", 1700, "Palma", "Valencia"),
    _S("MSC TARRAGONA", CONTAINER, "MSC", "PA", "Containers", 294, 13.5, 66000, 2010, "en", 6000, "Valencia", "La Spezia"),
    _S("CMA CGM BALEARES", CONTAINER, "CMA CGM", "MT", "Containers", 228, 11.5, 35000, 2015, "en", 3600, "Marseille-Fos", "Tanger Med"),
    _S("X-PRESS MONTSERRAT", CONTAINER, "X-Press Feeders", "LR", "Containers", 172, 9.5, 17000, 2019, "en", 1700, "Valencia", "Marseille-Fos"),
    _S("OPDR CANARIAS", CONTAINER, "OPDR", "PT", "Containers", 166, 9.2, 16000, 2017, "es", 1400, "Las Palmas", "Valencia"),
    _S("ZIM IBERIA", CONTAINER, "ZIM", "LR", "Containers", 260, 12.8, 55000, 2016, "en", 4900, "Valencia", "Haifa"),
    _S("HAPAG TARRACO", CONTAINER, "Hapag-Lloyd", "DE", "Containers", 300, 13.5, 75000, 2012, "en", 7000, "Genoa", "Valencia"),
    _S("EVER MARE", CONTAINER, "Evergreen Marine", "PA", "Containers", 300, 13.0, 76000, 2013, "en", 7000, "Piraeus", "Algeciras"),
    _S("ONE MEDITERRANEA", CONTAINER, "Ocean Network Express", "PA", "Containers", 294, 13.2, 72000, 2015, "en", 6700, "Valencia", "Genoa"),
    # Barcelona Cruise Terminal (Terminal S)
    _S("COSTA FORTUNA", CRUISE, "Costa Crociere", "IT", "Passengers", 272, 8.2, 102600, 2003, "it", 2700, "Marseille", "Palma", "9239783"),
    _S("SITGES STAR", CRUISE, "MSC Cruises", "MT", "Passengers", 294, 8.4, 92000, 2008, "it", 2550, "Genoa", "Valencia"),
    _S("MSC SEASCAPE", CRUISE, "MSC Cruises", "MT", "Passengers", 299, 8.6, 99000, 2012, "it", 3000, "Civitavecchia", "Palma"),
    _S("AZURE DREAM", CRUISE, "Azure Cruise Line", "MT", "Passengers", 268, 8.0, 85000, 2010, "en", 2100, "Palma", "Marseille"),
    _S("MISTRAL VOYAGER", CRUISE, "Mistral Cruises", "BS", "Passengers", 228, 6.8, 47800, 2016, "en", 930, "Valencia", "Palma"),
    _S("STAR OF ITHACA", CRUISE, "Aegean Star Cruises", "GR", "Passengers", 220, 7.2, 38000, 2006, "en", 1200, "Palma", "Marseille"),
    _S("CORAL SEAS", CRUISE, "Coral Seas Cruises", "BS", "Passengers", 239, 7.1, 66000, 2011, "en", 1250, "Palma", "Monaco"),
    _S("COSTA SERENA BAY", CRUISE, "Costa Crociere", "IT", "Passengers", 290, 8.3, 114000, 2007, "it", 3780, "Savona", "Palma"),
    # Ferry & Passenger Terminal (Moll de Ponent)
    _S("MSC AMBRA", CRUISE, "MSC Cruises", "PA", "Passengers", 274, 8.0, 89000, 2009, "it", 2550, "Genoa", "Marseille"),
    _S("AURORA BALEAR", CRUISE, "Balear Cruises", "ES", "Passengers", 210, 6.9, 40000, 2015, "es", 1100, "Palma", "Mahón"),
    _S("CELESTIAL AURORA", CRUISE, "Celestial Cruise Line", "MT", "Passengers", 251, 7.8, 77000, 2012, "en", 2000, "Valencia", "Palma"),
    _S("NORDIC SERENADE", CRUISE, "Nordic Ocean Cruises", "BS", "Passengers", 238, 7.0, 60000, 2014, "en", 1400, "Lisbon", "Marseille"),
    _S("HORIZON STAR", CRUISE, "Horizon Cruises", "MT", "Passengers", 262, 7.9, 69000, 2004, "en", 1830, "Palma", "Valencia"),
    _S("MEDITERRANEA", CRUISE, "Mediterranea Cruises", "IT", "Passengers", 290, 8.5, 108000, 2010, "it", 3080, "Civitavecchia", "Marseille"),
    _S("COSTA DIAMANTE", CRUISE, "Costa Crociere", "IT", "Passengers", 294, 8.3, 92700, 2009, "it", 2800, "Marseille", "Palma"),
    # Ro-Ro Terminal (Terminal E)
    _S("GRAND ZEPHYR", RORO, "Grimaldi Lines", "IT", "Vehicles and trucks", 200, 6.8, 50000, 2016, "it", 0, "Civitavecchia", "Valencia", "9812345"),
    _S("BALEARIC ZENITH", RORO, "Baleària", "ES", "Trailers and cars", 186, 6.5, 26000, 2018, "es", 0, "Palma", "Palma"),
    _S("CIUDAD DE PALMA", RORO, "Trasmed", "ES", "Trailers", 172, 6.4, 24000, 2008, "es", 0, "Palma", "Palma"),
    _S("GRANDE TARRAGONA", RORO, "Grimaldi Lines", "IT", "Cars and trailers", 220, 7.5, 63000, 2015, "it", 0, "Savona", "Valencia"),
    _S("MARTORELL SPIRIT", RORO, "Iberian Car Carriers", "MT", "New cars", 200, 9.0, 60000, 2012, "en", 0, "Zeebrugge", "Livorno"),
    _S("SICILIA EXPRESS", RORO, "Grimaldi Lines", "IT", "Trailers", 203, 7.0, 32000, 2010, "it", 0, "Palermo", "Tanger Med"),
    _S("MALLORCA LINK", RORO, "Baleària", "ES", "Trailers", 180, 6.6, 27000, 2017, "es", 0, "Palma", "Palma"),
    _S("SARDINIA BRIDGE", RORO, "Grimaldi Lines", "IT", "Trailers and cars", 210, 7.0, 36000, 2011, "it", 0, "Porto Torres", "Porto Torres"),
    # North Dock Bulk Terminal (Terminal C)
    _S("ATLANTIC HORIZON", BULK, "Transmediterranea", "MH", "Iron ore", 229, 13.5, 43000, 2011, "en", 0, "Sines", "Tarragona", "9456123"),
    _S("IRON BARCELONA", BULK, "Oldendorff Carriers", "LR", "Coal", 225, 13.8, 44000, 2013, "en", 0, "Algeciras", "Tarragona"),
    _S("AEGEAN PRIDE", BULK, "Star Bulk", "GR", "Grain", 199, 12.5, 32000, 2012, "en", 0, "Constanța", "Tarragona"),
    _S("STAR EBRO", BULK, "Star Bulk", "MH", "Soybeans", 229, 13.2, 43500, 2015, "en", 0, "Lisbon", "Valencia"),
    _S("GRAIN MERIDIAN", BULK, "Meridian Bulk", "PA", "Maize", 190, 12.0, 31000, 2009, "en", 0, "Constanța", "Algeciras"),
    _S("BALTIC ORE", BULK, "Baltic Ore Carriers", "MT", "Steel scrap", 180, 11.0, 23000, 2008, "en", 0, "Rotterdam", "Algiers"),
    # Portcemen Bulk Terminal (Moll de Contradic)
    _S("CATALONIA SPIRIT", BULK, "Grimaldi Lines", "MT", "Clinker", 190, 11.5, 30000, 2010, "en", 0, "Tarragona", "Dakar"),
    _S("LLOBREGAT TRADER", BULK, "Pérez Torres Marítima", "ES", "Cement", 160, 9.5, 15000, 2007, "es", 0, "Carboneras", "Oran"),
    _S("CEMENT ATLAS", BULK, "Atlas Cement Carriers", "MT", "Cement", 170, 10.0, 17000, 2012, "en", 0, "Sagunto", "Tanger Med"),
    _S("PORTCEMEN STAR", BULK, "Med Cement Shipping", "ES", "Clinker", 180, 10.8, 22000, 2014, "es", 0, "Málaga", "Lagos"),
    _S("CLINKER QUEEN", BULK, "Clinker Bulk Lines", "PA", "Clinker", 199, 11.8, 32000, 2011, "en", 0, "Tarragona", "Conakry"),
    # Liquid Bulk Terminal (Moll de l'Energia)
    _S("COSTA BRAVA", TANKER, "Ibaizabal Tankers", "ES", "Chemicals", 183, 11.0, 30000, 2012, "es", 0, "Tarragona", "Castellón"),
    _S("MONTJUIC STAR", LNG, "Enagás LNG Shipping", "ES", "LNG", 279, 11.5, 100000, 2019, "es", 0, "Ras Laffan", "Huelva"),
    _S("TRAMUNTANA BREEZE", TANKER, "Ibaizabal Tankers", "ES", "Biodiesel", 183, 10.5, 29500, 2015, "es", 0, "Castellón", "Marseille-Fos"),
    _S("TANKER IBERIA", TANKER, "Ibaizabal Tankers", "ES", "Gasoil", 183, 11.2, 30000, 2010, "es", 0, "Cartagena", "Palma", "9234567"),
    _S("IBERIAN GAS", LNG, "Enagás LNG Shipping", "ES", "LNG", 275, 11.3, 97000, 2017, "es", 0, "Sines", "Cartagena"),
    _S("PETRO TARRACO", TANKER, "Tarraco Tankers", "MT", "Gasoline", 228, 12.5, 42000, 2016, "en", 0, "Tarragona", "Valencia"),
    _S("SOLVENT EXPRESS", TANKER, "Med Chemical Tankers", "LR", "Methanol", 170, 10.2, 18000, 2013, "en", 0, "Rotterdam", "Ravenna"),
    # South General Cargo Terminal (Moll Sud)
    _S("NORDIC SUPPLY", GENERAL, "Nordic Shipping", "NO", "Steel coils", 140, 7.4, 8000, 2014, "en", 0, "Bilbao", "Livorno", "9345678"),
    _S("TARRAGONA TRADER", GENERAL, "Bergé Marítima", "MT", "Project cargo", 150, 8.0, 9600, 2012, "en", 0, "Tarragona", "Algiers"),
    _S("MALLORCA TRADER", GENERAL, "Baleària", "ES", "Timber", 130, 7.0, 6000, 2009, "es", 0, "Palma", "Palma"),
    _S("GIRONA EXPRESS", GENERAL, "Bergé Marítima", "MT", "Paper reels", 140, 7.6, 8200, 2013, "en", 0, "Rotterdam", "Genoa"),
    _S("MENORCA GALAXY", GENERAL, "Baleària", "ES", "Machinery", 125, 6.8, 5500, 2010, "es", 0, "Mahón", "Valencia"),
    _S("MARITIME STAR", GENERAL, "Star Coastal Lines", "MT", "Steel products", 150, 9.4, 9000, 2011, "en", 0, "Marseille-Fos", "Tunis", "9456782"),
)
SHIP_BY = {s.name: s for s in SHIPS}


def _pool(*names: str) -> tuple[str, ...]:
    return tuple(names)


BERTHS: tuple[Berth, ...] = (
    Berth("BEST-T2-B1", "Moll Adossat - Terminal H", BEST, CONTAINER, 400, 17.0, 41.3475, 2.1713, "south", "cycle", 23.0, 5.0,
          cranes=("crane-2", "crane-4", "crane-6"), pool=_pool(*[s.name for s in SHIPS[:10]])),
    Berth("BEST-T1-B4", "Moll de Barcelona - West Quay", BEST, CONTAINER, 400, 16.5, 41.3665, 2.1785, "north", "cycle", 22.0, 14.0,
          cranes=("crane-1", "crane-7", "crane-8"), pool=_pool(*[s.name for s in SHIPS[10:20]])),
    Berth("TERMINAL-C-P1", "Moll de Barcelona - Terminal S", "Barcelona Cruise Terminal", CRUISE, 300, 10.0, 41.3695, 2.1843, "north",
          "daily", window=(7.0, 7.75, 17.0, 17.75), pool=_pool(*[s.name for s in SHIPS[20:28]])),
    Berth("PONENT-B", "Moll de Ponent - Passenger Berth", "Ferry & Passenger Terminal", CRUISE, 300, 12.0, 41.3627, 2.1756, "south",
          "daily", window=(8.0, 8.75, 18.5, 19.25), pool=_pool(*[s.name for s in SHIPS[28:35]])),
    Berth("RO-RO-T2", "Moll Adossat - Terminal E", "Ro-Ro Terminal", RORO, 260, 11.5, 41.3596, 2.1767, "south", "cycle", 12.5, 2.0,
          pool=_pool(*[s.name for s in SHIPS[35:43]])),
    Berth("NORTH-DOCK-B8", "Moll de Costa - Terminal C", "North Dock Bulk Terminal", BULK, 290, 15.0, 41.3556, 2.1730, "south", "cycle", 37.0, 9.0,
          cranes=("crane-3",), pool=_pool(*[s.name for s in SHIPS[43:49]])),
    Berth("CONTRADIC-D", "Moll de Contradic - Portcemen", "Portcemen Bulk Terminal", BULK, 350, 14.0, 41.3501, 2.1723, "south", "cycle", 36.0, 21.0,
          cranes=("crane-9",), pool=_pool(*[s.name for s in SHIPS[49:54]])),
    Berth("LIQUID-T3-B2", "Moll de l'Energia - Liquid Terminal 3", "Liquid Bulk Terminal", TANKER, 280, 14.0, 41.3436, 2.1705, "south", "cycle", 30.0, 16.0,
          pool=_pool(*[s.name for s in SHIPS[54:61]])),
    Berth("SOUTH-CARGO-B3", "Moll Sud - General Cargo B3", "South General Cargo Terminal", GENERAL, 220, 11.0, 41.3531, 2.1716, "south", "cycle", 22.0, 11.0,
          cranes=("crane-5",), pool=_pool(*[s.name for s in SHIPS[61:67]])),
)
BERTH_BY = {b.code: b for b in BERTHS}
HOME_BERTH = {name: b for b in BERTHS for name in b.pool}


def _key(s: Any) -> str:
    s = re.sub(r"^(m/?v|m/?t|ms|mt|ss)\s+", "", str(s).strip(), flags=re.I)
    return re.sub(r"[^A-Z0-9]", "", s.upper().replace("Í", "I").replace("À", "A").replace("Ç", "C"))


_SHIP_KEYS: dict[str, Ship] = {}
for _s in SHIPS:
    for _k in (_s.name, _s.imo, _s.mmsi):
        _SHIP_KEYS[_key(_k)] = _s


def find_ship(ref: Any) -> Ship:
    k = _key(ref)
    if not k:
        raise ToolError("Give a ship's name or its IMO number.")
    if k in _SHIP_KEYS:
        return _SHIP_KEYS[k]
    hits = list(dict.fromkeys(s for kk, s in _SHIP_KEYS.items() if k in kk))
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise ToolError(f"'{ref}' matches several ships: {', '.join(s.name for s in hits[:6])}. Which one?")
    raise ToolError(f"No ship called '{ref}' calls at the {PORT_NAME}. Use acq_port_overview to see the ships in port and expected.")


def find_berth(ref: Any) -> Berth:
    k = _key(ref)
    for b in BERTHS:
        if k in (_key(b.code), _key(b.name)):
            return b
    hits = [b for b in BERTHS if k and (k in _key(b.code) or k in _key(b.name) or k in _key(b.terminal))]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise ToolError(f"'{ref}' matches several berths: {', '.join(b.code for b in hits)}. Which one?")
    raise ToolError(f"No berth '{ref}'. Berths: {', '.join(b.code for b in BERTHS)}.")


# --------------------------------------------------------------------------- the planning rules (as AcquaMinds plans)
def required_tugs(loa: float, hazardous: bool) -> int:
    tugs = 0 if loa < 100 else 1 if loa < 150 else 2 if loa < 250 else 3 if loa < 300 else 4
    return max(tugs, 1) + 1 if hazardous else tugs


def min_pull_t(s: Ship) -> float:
    return round(s.loa * 0.35 + s.gt / 1000 * 0.7, 1)


def pilot_certificate(s: Ship) -> str:
    if s.hazardous:
        return "LNG/Hazmat"
    if s.draft >= 12.0:
        return "Deep Draft"
    return "Cruise" if s.type == CRUISE else "Standard"


def fits(s: Ship, b: Berth) -> list[str]:
    """Why a berth cannot take a ship (an empty list: it fits)."""
    why = []
    if b.kind not in FITS[s.type]:
        why.append(f"{b.terminal} takes {b.kind} ships, not {s.type}")
    if s.loa > b.max_loa_m:
        why.append(f"{s.loa:g} m long; the berth takes up to {b.max_loa_m:g} m")
    if s.draft + UKC_M > b.depth_m:
        why.append(f"needs {s.draft + UKC_M:.1f} m of water (draft {s.draft:g} m + {UKC_M:g} m under the keel); the berth has {b.depth_m:g} m")
    return why


def needs(s: Ship, v: "Visit | None" = None) -> dict:
    """What a ship needs; with its call, the call's planned time alongside instead of the usual one for its type."""
    tugs = required_tugs(s.loa, s.hazardous)
    cranes = "2 to 3 (one per 400 TEU, from the terminal's cranes)" if s.type == CONTAINER else 1 if s.type in (BULK, GENERAL) else 0
    hours = {CRUISE: 10, RORO: 8, BULK: 30, TANKER: 24, LNG: 24, GENERAL: 16}.get(s.type)
    return {"berth_types": list(FITS[s.type]), "min_berth_length_m": s.loa, "min_depth_m": round(s.draft + UKC_M, 1), "tugs": tugs,
            "min_bollard_pull_t": min_pull_t(s) if tugs else 0, "pilot_certificate": pilot_certificate(s) if s.gt >= 500 else None,
            "cranes": cranes, **({"planned_hours_alongside": round(v.stay.total_seconds() / 3600, 2)} if v else
                                 {"usual_hours_alongside": hours or "crane moves / (cranes x 30 an hour) + 1 h"}),
            "towage_contract": s.towage_contract}


def _in_service(code: str, t: datetime) -> bool:
    for eq, _, _, every, start, length in MAINTENANCE:
        if eq == code:
            day = (t - EPOCH).days
            if (day - start) % every < length:
                return False
    return True


def _maintenance_note(code: str, t: datetime) -> str | None:
    for eq, label, reason, every, start, length in MAINTENANCE:
        if eq == code and not _in_service(code, t):
            day = (t - EPOCH).days
            back = EPOCH + timedelta(days=day - (day - start) % every + length)
            return f"{reason}, back in service {lt(back)}"
    return None


def _berth_closed(b: Berth, t0: datetime, t1: datetime) -> str | None:
    if b.code not in BERTH_CLOSURES:
        return None
    weekday, h0, h1, reason = BERTH_CLOSURES[b.code]
    t = t0
    while t < t1:
        loc = t + _offset(t)
        if loc.weekday() == weekday and h0 <= loc.hour + loc.minute / 60 < h1:
            return f"{reason} ({['Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays', 'Sundays'][weekday]} {h0:02.0f}:00-{h1:02.0f}:00)"
        t += 30 * MIN
    return None


# --------------------------------------------------------------------------- the calls
@dataclass(frozen=True)
class Visit:
    ref: str
    ship: Ship
    berth: Berth
    n: int
    start: datetime  # planned berthing (all fast)
    end: datetime  # planned unberthing (let go)
    wait: timedelta  # planned time at anchor
    deviation: timedelta  # arrival at the anchorage against the declared ETA
    late_in: timedelta  # berths this much after the plan
    overrun: timedelta  # cargo work runs this much over
    cranes: tuple[str, ...]
    teu_off: int
    teu_on: int

    @property
    def eta(self) -> datetime:
        return self.start - PASSAGE - self.wait

    @property
    def arrived(self) -> datetime:
        return self.eta + self.deviation

    @property
    def berth_at(self) -> datetime:
        return self.start + self.late_in

    @property
    def leaves_at(self) -> datetime:  # a cruise ship keeps its sailing time for its passengers
        return self.end + self.overrun + (timedelta(0) if self.ship.type == CRUISE else self.late_in)

    @property
    def stay(self) -> timedelta:
        return self.end - self.start

    @property
    def gone_at(self) -> datetime:
        return self.leaves_at + H


def _visit(b: Berth, n: int) -> Visit | None:
    key = (b.code, n)
    if b.rhythm == "daily":
        wall = datetime.combine(EPOCH.date() + timedelta(days=n), datetime.min.time(), tzinfo=UTC)
        off = _offset(wall + 6 * H)
        if _u(*key, "call") < 0.12 or (b.code in BERTH_CLOSURES and wall.weekday() == BERTH_CLOSURES[b.code][0]):
            return None
        a0, a1, d0, d1 = b.window
        start = wall + timedelta(hours=round(_between(a0, a1, *key, "in") * 4) / 4) - off
        end = wall + timedelta(hours=round(_between(d0, d1, *key, "out") * 4) / 4) - off
    else:
        c0 = EPOCH + timedelta(hours=b.phase_h + n * b.cycle_h)
        lead = timedelta(hours=round(_between(0.5, 1.5, *key, "lead") * 4) / 4)
        start = c0 + lead
        end = None
    ship = SHIP_BY[b.pool[n % len(b.pool)]]
    cranes: tuple[str, ...] = ()
    teu_off = teu_on = 0
    if ship.type == CONTAINER:
        free = [c for c in b.cranes if _in_service(c, start)]
        count = min(len(free), 3 if _u(*key, "cranes") < 0.8 else 2)
        cranes = tuple(free[:count])
        f = _between(0.75, 0.98, *key, "f") if b.code == "BEST-T2-B1" else _between(0.45, 0.95, *key, "f")
        teu_off = int(round(count * 400 * f, -1))
        teu_on = int(round(teu_off * _between(0.8, 1.0, *key, "r"), -1))
        hours = 1 + (teu_off + teu_on) / 1.5 / (count * 30)
    else:
        cranes = b.cranes[:1] if ship.type in (BULK, GENERAL) else ()
        lo, hi = {RORO: (7, 9), BULK: (26, 32), TANKER: (21, 26), LNG: (21, 26), GENERAL: (14, 18), CRUISE: (9, 12)}[ship.type]
        hours = _between(lo, hi, *key, "stay")
    if end is None:
        hours = min(hours, b.cycle_h - (start - c0).total_seconds() / 3600 - 1.5)
        end = start + timedelta(hours=math.ceil(hours * 4) / 4)
    r = _u(*key, "wait")
    wait = timedelta(minutes=round(_between(18, 60, *key, "w") if r < 0.7 else _between(60, 150, *key, "w") if r < 0.92 else _between(150, 300, *key, "w")))
    late = _u(*key, "late") < 0.16 and wait <= 60 * MIN
    late_in = timedelta(minutes=round(_between(12, 45, *key, "li"))) if late else timedelta(0)
    deviation = wait + late_in if late else timedelta(minutes=round(_between(-10, 12, *key, "dev")))
    overrun = timedelta(minutes=round(_between(20, 60, *key, "ov"))) if _u(*key, "overrun") < 0.2 else timedelta(0)
    ref = "PC-" + hashlib.blake2b(f"{b.code}|{n}".encode(), digest_size=3).hexdigest().upper()
    return Visit(ref, ship, b, n, start, end, wait, deviation, late_in, overrun, cranes, teu_off, teu_on)


_visit = lru_cache(maxsize=4096)(_visit)


def visits_between(t0: datetime, t1: datetime) -> list[Visit]:
    """Every call whose time in port (from 12 hours before its ETA to an hour after it leaves) touches [t0, t1)."""
    out = []
    for b in BERTHS:
        step = 24.0 if b.rhythm == "daily" else b.cycle_h
        phase = 0.0 if b.rhythm == "daily" else b.phase_h
        n0 = math.floor(((t0 - EPOCH).total_seconds() / 3600 - phase) / step) - 3
        n1 = math.ceil(((t1 - EPOCH).total_seconds() / 3600 - phase) / step) + 2
        for n in range(n0, n1 + 1):
            v = _visit(b, n)
            if v and v.gone_at >= t0 and v.eta - 12 * H < t1:
                out.append(v)
    return sorted(out, key=lambda v: v.berth_at)


def phase_of(v: Visit, now: datetime) -> str:
    if now >= v.gone_at:
        return "Departed"
    if now >= v.leaves_at:
        return "Leaving"
    if now >= v.berth_at:
        return "At berth"
    if now >= v.berth_at - PASSAGE and now >= v.arrived:
        return "Berthing"
    if now >= v.arrived:
        return "At anchorage"
    if now >= v.arrived - 6 * H:
        return "Approaching"
    return "Expected"


def approved_at(v: Visit) -> datetime:
    """When the Port Authority approved Nova's berth plan for the call. Nova proposes as the ship reaches the
    anchorage; most plans are approved within minutes, some wait longer (never past the pilot's boarding)."""
    if _u(v.ref, "proposed") < 0.35:
        return max(v.arrived + 4 * MIN, min(v.arrived + 90 * MIN, v.berth_at - 50 * MIN))
    return v.arrived + timedelta(minutes=round(_between(4, 14, v.ref, "ans")))


def decision_of(v: Visit, now: datetime) -> str:
    """The berth plan's state: what the AcquaMinds agents and the Port Authority have done with it."""
    phase = phase_of(v, now)
    if phase in ("Expected", "Approaching"):
        return "Forecast (planned when the ship reaches the anchorage)"
    if now < approved_at(v):
        return "Proposed by Nova, waiting for the Port Authority"
    return "Approved by the Port Authority"


# --------------------------------------------------------------------------- crews: who does which job
@dataclass
class Job:
    ref: str
    visit: Visit
    part: str  # arrival | departure
    kind: str  # towage | pilotage
    start: datetime
    end: datetime
    need: int = 0
    pull: float = 0.0
    cert: str = ""
    crew: tuple[str, ...] = ()
    called_out: bool = False

    @property
    def shift(self) -> timedelta:
        return self.visit.berth_at - self.visit.start if self.part == "arrival" else self.visit.leaves_at - self.visit.end

    @property
    def actual_start(self) -> datetime:
        return self.start + self.shift

    @property
    def actual_end(self) -> datetime:
        return self.end + self.shift


def _on_shift(p: Pilot, t: datetime) -> bool:
    h0, h1 = SHIFTS[p.shift]
    h = _local_hour(t)
    return h0 <= h < h1 if h0 < h1 else (h >= h0 or h < h1)


@dataclass
class Plan:
    anchor: datetime
    visits: list[Visit]
    jobs: list[Job]
    conflicts: list[dict]
    loads: list[dict]


def _job_windows(v: Visit) -> list[Job]:
    s = v.ship
    tugs = required_tugs(s.loa, s.hazardous)
    out = [Job(f"{v.ref}-AP", v, "arrival", "pilotage", v.start - 75 * MIN, v.start, cert=pilot_certificate(s)),
           Job(f"{v.ref}-DP", v, "departure", "pilotage", v.end - 15 * MIN, v.end + 45 * MIN, cert=pilot_certificate(s))]
    if tugs:
        out += [Job(f"{v.ref}-AT", v, "arrival", "towage", v.start - 45 * MIN, v.start, tugs, min_pull_t(s)),
                Job(f"{v.ref}-DT", v, "departure", "towage", v.end - 10 * MIN, v.end + 30 * MIN, tugs, min_pull_t(s))]
    return out


def _choose_tugs(job: Job, free_at: dict[str, datetime]) -> tuple[str, ...]:
    contract = job.visit.ship.towage_contract
    ready = [t for t in TUGS if _in_service(t.code, job.start) and free_at[t.code] <= job.start]
    # the contract company's tugs first; then the tug that came free last, as the dispatcher keeps the boats
    # already out on the water working and the others resting at the base
    ready.sort(key=lambda t: (t.company != contract, -free_at[t.code].timestamp(), -t.pull_t))
    chosen = ready[:job.need]
    if sum(t.pull_t for t in chosen) < job.pull:
        chosen = sorted(ready, key=lambda t: (-t.pull_t, t.company != contract))[:job.need]
        extra = [t for t in sorted(ready, key=lambda t: -t.pull_t) if t not in chosen]
        while sum(t.pull_t for t in chosen) < job.pull and extra and len(chosen) < 6:
            chosen.append(extra.pop(0))
    if len(chosen) < job.need:  # not enough tugs free: the next to come free (the job may start late)
        later = sorted((t for t in TUGS if _in_service(t.code, job.start) and t not in chosen), key=lambda t: free_at[t.code])
        chosen += later[:job.need - len(chosen)]
    return tuple(t.code for t in chosen)


def _choose_pilot(job: Job, free_at: dict[str, datetime]) -> tuple[str, bool]:
    able = [p for p in PILOTS if job.cert in p.certificates]
    ready = [p for p in able if free_at[p.code] <= job.start]
    on = [p for p in ready if _on_shift(p, job.start)]
    pool = on or ready
    if pool:  # keep the specialists free: the pilot with the fewest certificates beyond the job's, free the longest
        p = min(pool, key=lambda p: (len(p.certificates), free_at[p.code]))
        return p.code, not on
    p = min(able, key=lambda p: free_at[p.code])
    return p.code, True


@lru_cache(maxsize=6)
def plan_for(anchor: datetime) -> Plan:
    """Crews and loads for the calls around a six-hour anchor (the same all through those six hours)."""
    visits = visits_between(anchor - 30 * H, anchor + 60 * H)
    jobs = sorted((j for v in visits for j in _job_windows(v)), key=lambda j: (j.start, j.kind))
    tug_free = {t.code: EPOCH for t in TUGS}
    pilot_free = {p.code: EPOCH for p in PILOTS}
    for j in jobs:
        if j.kind == "towage":
            j.crew = _choose_tugs(j, tug_free)
            for c in j.crew:
                tug_free[c] = max(tug_free[c], j.start) + (j.end - j.start) + 10 * MIN
        else:
            code, called = _choose_pilot(j, pilot_free)
            j.crew, j.called_out = (code,), called
            pilot_free[code] = max(pilot_free[code], j.start) + (j.end - j.start) + 15 * MIN
    held: dict[str, dict] = {}
    by_crew: dict[str, list[Job]] = {}
    for j in jobs:
        for c in j.crew:
            by_crew.setdefault(c, []).append(j)
    for code, lst in by_crew.items():
        lst.sort(key=lambda j: j.start)
        for a, b in zip(lst, lst[1:]):
            buffer = 10 * MIN if a.kind == "towage" else 15 * MIN
            late = a.actual_end + buffer - b.actual_start
            if late > 5 * MIN and a.visit.ref != b.visit.ref:
                c = held.setdefault(b.ref, {"crews": [], "held_by": a, "job": b, "late": late})
                c["crews"].append(code)
                if late > c["late"]:
                    c["late"], c["held_by"] = late, a
    return Plan(anchor, visits, jobs, list(held.values()), _loads(visits))


def plan_at(now: datetime) -> Plan:
    return plan_for(_floor(now, 6 * H))


def _crew_label(code: str) -> str:
    return TUG_BY[code].name if code in TUG_BY else PILOT_BY[code].name if code in PILOT_BY else CRANE_BY[code].name


def _crew_ref(name: Any, kind: str | None = None) -> str:
    k = _key(name)
    pools = [(t.code, t.name) for t in TUGS] if kind != "pilotage" else []
    pools += [(p.code, p.name) for p in PILOTS] if kind != "towage" else []
    for code, label in pools:
        if k in (_key(code), _key(label), _key(label.replace("Capt. ", ""))):
            return code
    hits = [code for code, label in pools if k and k in _key(label)]
    if len(hits) == 1:
        return hits[0]
    raise ToolError(f"No tug or pilot called '{name}'. Tugs: {', '.join(t.name for t in TUGS)}. Pilots: {', '.join(p.name for p in PILOTS)}.")


def job_status(j: Job, now: datetime) -> str:
    if now >= j.actual_end:
        return "Done"
    if now >= j.actual_start:
        return "In progress"
    if now >= j.actual_start - 30 * MIN:
        return "On the way"
    return "Seen" if now >= j.start - 3 * H else "Assigned"


def _job_out(j: Job, now: datetime) -> dict:
    out = {"job": f"{j.kind} {j.part}", "ship": j.visit.ship.name, "berth": j.visit.berth.code, "from": lt(j.actual_start), "to": lt(j.actual_end),
           "status": job_status(j, now)}
    if j.kind == "towage":
        out.update(tugs=[_crew_label(c) for c in j.crew], tugs_needed=j.need, bollard_pull_t={"together": sum(TUG_BY[c].pull_t for c in j.crew), "needed": j.pull})
        out["meets_ship"] = f"off the {j.visit.berth.entrance} entrance" if j.part == "arrival" else f"at {j.visit.berth.code}"
    else:
        out.update(pilot=_crew_label(j.crew[0]), certificate=j.cert, boards="in the anchorage" if j.part == "arrival" else f"at {j.visit.berth.code}")
        if j.called_out:
            out["note"] = "called out from the off-duty shift"
    if j.shift > timedelta(0):
        out["running_late"] = _dur(j.shift)
    return out


# --------------------------------------------------------------------------- the road: containers and trucks
def _iso6346(owner: str, serial: int) -> str:
    vals = {c: v for c, v in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", [10, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 34, 35, 36, 37, 38])}
    code = f"{owner}{serial:06d}"
    total = sum((vals[c] if c.isalpha() else int(c)) * 2**i for i, c in enumerate(code))
    return f"{code}{total % 11 % 10}"


def _loads(visits: list[Visit]) -> list[dict]:
    """Import containers leaving the BEST terminal by road, with their gate slot and truck."""
    loads = []
    for v in visits:
        if v.ship.type != CONTAINER:
            continue
        owner = OWNER_CODES.get(v.ship.operator, "BCNU")
        count = max(8, min(22, v.teu_off // 55))
        work = v.stay * 0.6  # the containers are all off by 60% of the stay
        for i in range(count):
            k = (v.ref, i)
            size = "45R1" if _u(*k, "type") < 0.15 else "22G1" if _u(*k, "type") < 0.45 else "45G1"
            r = _u(*k, "customs")
            ready = v.berth_at + 30 * MIN + work * (i + 1) / count
            dest, drive, km = _pick(DESTINATIONS, *k, "dest")
            loads.append({"container": _iso6346(owner, int(_u(*k, "serial") * 999999)), "size_type": size,
                          "description": {"45R1": "40 ft reefer", "22G1": "20 ft dry", "45G1": "40 ft high cube"}[size],
                          "weight_t": round(_between(8, 24, *k, "w") if size == "22G1" else _between(10, 28, *k, "w"), 1),
                          "ship": v.ship.name, "visit": v.ref, "ready_at": ready, "destination": dest, "drive_min": drive, "km": km,
                          "customs": "Released" if r < 0.8 else "Physical inspection" if r < 0.88 else "Held",
                          "released_at": ready if r < 0.8 else ready + timedelta(hours=_between(2, 7, *k, "rel")) if r < 0.94 else None,
                          "company": "Llobregat Haulage" if _u(*k, "company") < 0.4 else "Vallès Trucking"})
    loads.sort(key=lambda x: x["ready_at"])
    truck_free = {plate: EPOCH for trucks in TRUCK_COMPANIES.values() for plate, _ in trucks}
    slot_count: dict[datetime, int] = {}
    for ld in loads:
        if ld["released_at"] is None:
            continue
        # the haulier takes the load from the queue: Llobregat's dispatcher picks loads in the app, Vallès is assigned at once
        lag = _between(20, 100, ld["container"], "take") if ld["company"] == "Llobregat Haulage" else _between(5, 15, ld["container"], "take")
        ld["taken_at"] = max(ld["ready_at"], ld["released_at"]) + timedelta(minutes=lag)
        earliest = ld["taken_at"] + 15 * MIN
        slot = _floor(earliest, SLOT) + (SLOT if earliest > _floor(earliest, SLOT) else timedelta(0))
        trucks = [plate for plate, _ in TRUCK_COMPANIES[ld["company"]]]
        for _ in range(48):
            if slot_count.get(slot, 0) < TRUCKS_PER_SLOT:
                ok = [p for p in trucks if truck_free[p] <= slot - 10 * MIN]
                if ok:
                    plate = min(ok, key=lambda p: (truck_free[p], p))
                    slot_count[slot] = slot_count.get(slot, 0) + 1
                    delivered = slot + 35 * MIN + timedelta(minutes=ld["drive_min"])
                    truck_free[plate] = delivered + timedelta(minutes=ld["drive_min"]) + 10 * MIN
                    ld.update(slot=slot, truck=plate, delivered_at=delivered)
                    break
            slot += SLOT
    return loads


def _driver(plate: str) -> tuple[str, str]:
    for company, trucks in TRUCK_COMPANIES.items():
        for p, d in trucks:
            if p == plate:
                return company, d
    return "", ""


def _released(ld: dict, now: datetime) -> bool:
    return ld["customs"] == "Released" or (ld["released_at"] is not None and now >= ld["released_at"])


def _has_truck(ld: dict, now: datetime) -> bool:
    """A truck is booked for the load: it is released and a haulier has taken it."""
    return bool(ld.get("truck")) and _released(ld, now) and now >= ld.get("taken_at", ld["ready_at"])


def load_status(ld: dict, now: datetime) -> tuple[str, list[str]]:
    if now < ld["ready_at"]:
        return "Still aboard, being discharged", []
    if ld["customs"] != "Released" and (ld["released_at"] is None or now < ld["released_at"]):
        return ("Held by customs" if ld["customs"] == "Held" else "Waiting for a customs inspection"), []
    if not _has_truck(ld, now):
        return "Ready, waiting for a truck", []
    slot = ld["slot"]
    if now < slot - 15 * MIN:
        return f"Truck {ld['truck']} booked for the {hm(slot)} slot", []
    if now < slot + 10 * MIN:
        return "At the gate", list(GATE_STEPS[:1])
    if now < slot + 35 * MIN:
        return "Loading", list(GATE_STEPS[:2])
    if now < ld["delivered_at"]:
        left = ld["km"] * (ld["delivered_at"] - now) / timedelta(minutes=ld["drive_min"])
        return f"On the road to {ld['destination']}, {max(1, round(left))} km to go", list(GATE_STEPS)
    return f"Delivered at {hm(ld['delivered_at'])}", list(GATE_STEPS)


# --------------------------------------------------------------------------- messages
_MSG = {
    "anchored": {"en": "{control}, {control}, this is {ship}, {ship}. We are anchored in the eastern anchorage, position {pos}. Draft {draft} metres. Ready to proceed to our berth. Over."},
    "anchored_reply": {"en": "{ship}, {control}. Your berth is {berth} at {time}. The pilot boards at {boards} in the anchorage, {tugs} will meet you off the {entrance} entrance. Over."},
    "leaving": {"en": "{control}, this is {ship} at {berth}. Cargo operations completed, we are ready to unberth. Requesting pilot and tugs. Over."},
    "leaving_reply": {"en": "{ship}, {control}. The pilot boards at {boards}, {tugs} standing by. Clear to unberth at {time}, leave by the {entrance} entrance. Over."},
    "water": {"es": "{greeting}. Para el {ship} en {berth} necesitamos {qty} m³ de agua dulce, a ser posible antes de las {time}. Gracias.",
              "en": "{greeting}. {ship} at {berth} needs {qty} m³ of fresh water, if possible before {time}. Thank you."},
    "water_reply": {"es": "Hola, confirmado: {qty} m³ de agua dulce para el {ship}, {slot}. Toma de agua en el muelle. Un saludo, Control Portuario de Barcelona.",
                    "en": "Confirmed: {qty} m³ of fresh water for {ship}, {slot}, from the hydrant at the berth. Barcelona Port Control."},
    "provisions": {"es": "Hola, el {ship} tiene una entrega de provisiones (3 palés, refrigerado). ¿Puede entrar el proveedor al muelle a las {time}?",
                   "en": "Hello, {ship} has a provisions delivery (3 pallets, chilled). Can the supplier come to the quay at {time}?"},
    "provisions_reply": {"es": "Sí, Catalunya Ship Supply puede entrar por el acceso de la terminal, {slot}. Un saludo, Control Portuario de Barcelona.",
                         "en": "Yes, Catalunya Ship Supply can come in by the terminal gate, {slot}. Barcelona Port Control."},
    "waste": {"es": "Solicitamos retirada de residuos MARPOL Anexo V (basuras, {qty} m³) para el {ship} en {berth}. Gracias.",
              "en": "We request removal of MARPOL Annex V garbage ({qty} m³) for {ship} at {berth}. Thank you."},
    "waste_reply": {"es": "Confirmado: Ecoport retirará {qty} m³ de basuras (Anexo V) del {ship}, {slot}. Un saludo, Control Portuario de Barcelona.",
                    "en": "Confirmed: Ecoport will remove {qty} m³ of Annex V garbage from {ship}, {slot}. Barcelona Port Control."},
    "bunkers": {"en": "Subject: Bunker request {ship}\n\nDear Port Control,\nPlease arrange {qty} t of VLSFO for {ship} alongside {berth}, delivered by barge during cargo operations. The ship's bunker checklist is attached.\n\nBest regards,\n{agency}",
                "it": "Oggetto: Richiesta bunker {ship}\n\nGentile Controllo Portuale,\nvi chiediamo {qty} t di VLSFO per la {ship} all'ormeggio {berth}, con bettolina durante le operazioni. In allegato la checklist bunker della nave.\n\nCordiali saluti,\n{agency}"},
    "bunkers_reply": {"en": "Dear {agency},\n{qty} t of VLSFO for {ship} is booked with MedFuel Bunkering (barge MONTSENY), {slot}. Please keep the bunker checklist on the bridge.\n\nBarcelona Port Control",
                      "it": "Gentile {agency},\n{qty} t di VLSFO per la {ship} sono prenotate con MedFuel Bunkering (bettolina MONTSENY), {slot}. Tenete la checklist bunker in plancia.\n\nControllo Portuale di Barcellona"},
    "later": {"en": "Subject: {ship}, later berthing\n\nDear Port Control,\nDue to cargo readiness at the terminal we kindly ask to berth {ship} about {hours} hours later than planned. Please advise the new time.\n\nBest regards,\n{agency}",
              "it": "Oggetto: {ship}, ormeggio posticipato\n\nGentile Controllo Portuale,\nper la nave {ship} chiediamo di ormeggiare circa {hours} ore più tardi rispetto al piano, per la merce non ancora pronta. Attendiamo il nuovo orario.\n\nCordiali saluti,\n{agency}"},
    "later_reply": {"en": "Dear {agency},\nNew berthing time for {ship}: {berth} at {time}. The ship keeps its place at anchor until then.\n\nBarcelona Port Control",
                    "it": "Gentile {agency},\nnuovo orario per la {ship}: {berth} alle {time}. La nave resta all'ancora fino ad allora.\n\nControllo Portuale di Barcellona"},
    "eta": {"en": "Subject: {ship}, revised ETA\n\nDear Port Control,\n{ship} reports a revised ETA at the anchorage of {eta}, after head winds in the Gulf of Lion. We will keep you updated.\n\nBest regards,\n{agency}"},
    "eta_reply": {"en": "Dear {agency},\nNoted: {ship} at the anchorage at {eta}. Berth {berth} is now planned at {time}.\n\nBarcelona Port Control"},
    "medical": {"en": "PAN-PAN, PAN-PAN, PAN-PAN. {control}, this is {ship}. A crew member with a suspected heart attack, conscious and breathing. Requesting medical assistance and priority berthing. Our position {pos}. Over."},
    "medical_reply": {"en": "{ship}, {control}. Priority berthing at {berth}, pilot boards at {boards}. Ambulance waiting on the quay. Report any change on channel 12. Over."},
}
_UNDERSTOOD = {
    "anchored": "{ship} is at anchor and ready for its berth.", "leaving": "{ship} has finished cargo work at {berth} and asks for the pilot and tugs to leave.",
    "water": "{ship} at {berth} asks for {qty} m³ of fresh water before {time}.", "provisions": "{ship} has a chilled provisions delivery (3 pallets) for {time}.",
    "waste": "{ship} at {berth} asks for removal of {qty} m³ of MARPOL Annex V garbage.", "bunkers": "{ship} asks for {qty} t of VLSFO by barge at {berth}.",
    "later": "{ship} asks to berth about {hours} hours later than planned.", "eta": "{ship} now expects to reach the anchorage at {eta}.",
    "medical": "PAN-PAN from {ship}: suspected heart attack aboard; medical help and priority berthing needed.",
}
_HANDLER = {"anchored": ("Nova", "Berth plan"), "leaving": ("Compass", "Departure"), "water": ("Tide", "Fresh water"), "provisions": ("Tide", "Provisions"),
            "waste": ("Tide", "Waste removal"), "bunkers": ("Tide", "Bunkers"), "later": ("Nova", "Later berthing"), "eta": ("Compass", "New ETA"),
            "medical": ("Beacon", "Emergency")}
_CHANNEL = {"anchored": "VHF 12", "leaving": "VHF 12", "medical": "VHF 16 and 12", "water": "WhatsApp", "provisions": "WhatsApp", "waste": "WhatsApp",
            "bunkers": "Email", "later": "Email", "eta": "Email"}


def _anchor_spot(v: Visit) -> tuple[float, float]:
    r, c = int(_u(v.ref, "row") * 5), int(_u(v.ref, "col") * 4)
    return round(ANCHORAGE_SW[0] + r * 600 / 111320, 5), round(ANCHORAGE_SW[1] + c * 600 / (111320 * math.cos(math.radians(41.33))), 5)


def _fmt_pos(p: tuple[float, float]) -> str:
    def dm(x: float, pos: str, neg: str) -> str:
        d = abs(x)
        return f"{int(d):02d}°{(d - int(d)) * 60:04.1f}'{pos if x >= 0 else neg}"
    return f"{dm(p[0], 'N', 'S')} {dm(p[1], 'E', 'W')}"


def medical_calls(visits: list[Visit]) -> list[Visit]:
    """The calls that bring a sick or injured crew member in: on about half the days, one ship coming in."""
    out = []
    for v in visits:
        day = ((v.arrived + _offset(v.arrived)).date() - EPOCH.date()).days
        if _u(day, "medical") < 0.6 and v.ship.type in (CONTAINER, BULK, GENERAL, RORO) and _u(day, "medical_ship", v.ref) < 0.15:
            out.append(v)
    return out


def _slot_text(lang: str, start: datetime, end: datetime) -> str:
    return {"es": f"de {hm(start)} a {hm(end)}", "it": f"dalle {hm(start)} alle {hm(end)}"}.get(lang, f"{hm(start)} to {hm(end)}")


def _greeting(lang: str, t: datetime) -> str:
    h = _local_hour(t)
    if lang == "es":
        return "Buenos días" if 6 <= h < 14 else "Buenas tardes" if 14 <= h < 21 else "Buenas noches"
    return "Good morning" if 6 <= h < 12 else "Good afternoon" if 12 <= h < 18 else "Good evening"


def _ceil_q(t: datetime) -> datetime:
    f = _floor(t, 15 * MIN)
    return f if f == t else f + 15 * MIN


SERVICE_MIN_HOURS = {"fresh water": 1.0, "bunkers": 3.0, "waste removal": 1.0, "provisions": 1.0, "mooring": 0.5}


def service_hours(service: str, qty: float) -> float:
    rate = SERVICE_PROVIDERS[service][2]
    return max(SERVICE_MIN_HOURS[service], math.ceil((qty / rate if rate else 0) * 4) / 4)


def service_start(v: Visit, service: str, asked: datetime, wanted: datetime | None = None) -> datetime:
    """The earliest a service can start: after its notice time, once the ship is alongside, and not before the time asked for."""
    return _ceil_q(max(asked + timedelta(hours=SERVICE_PROVIDERS[service][1]), v.berth_at + 30 * MIN, wanted or asked))


def _messages(visits: list[Visit], jobs_by_ref: dict[str, Job], now: datetime) -> list[dict]:
    out = []

    def add(v: Visit, kind: str, at: datetime, lang: str, sender: str, values: dict, reply_at: datetime | None, pending_note: str = "", case_open: bool = False,
            service: tuple[datetime, float] | None = None):
        if at > now or at < now - 30 * H:
            return
        ref = {"VHF 12": "VHF", "VHF 16 and 12": "VHF", "WhatsApp": "WA", "Email": "EM"}[_CHANNEL[kind]] + "-" + \
            hashlib.blake2b(f"{v.ref}|{kind}".encode(), digest_size=2).hexdigest().upper()
        text = _MSG[kind][lang].format(**values)
        agent, topic = _HANDLER[kind]
        replied = reply_at is not None and reply_at <= now
        item = {"id": ref, "received_at": at, "channel": _CHANNEL[kind], "language": LANGUAGES[lang], "lang": lang, "from": sender, "ship": v.ship.name,
                "visit": v.ref, "kind": kind, "topic": topic, "text": text, "understood": _UNDERSTOOD[kind].format(**values), "handled_by": agent,
                "reply": _MSG[kind + "_reply"][lang].format(**values) if replied else None, "replied_at": reply_at if replied else None,
                "status": f"Answered at {hm(reply_at)}" if replied else (pending_note or "Waiting for port control"), "case_open": case_open and not replied,
                "service": service}
        out.append(item)

    bunkers: list[tuple[datetime, Visit, int, dict, str]] = []
    for v in visits:
        s, b = v.ship, v.berth
        ap, dp = jobs_by_ref.get(f"{v.ref}-AP"), jobs_by_ref.get(f"{v.ref}-DP")
        at, dt = jobs_by_ref.get(f"{v.ref}-AT"), jobs_by_ref.get(f"{v.ref}-DT")
        tugs_in = f"{len(at.crew)} tugs ({', '.join(_crew_label(c) for c in at.crew)})" if at else "no tug needed"
        tugs_out = f"{len(dt.crew)} tugs" if dt else "no tug needed"
        base = {"control": CONTROL, "ship": s.name, "berth": b.code, "entrance": b.entrance, "agency": s.agency, "draft": f"{s.draft:g}",
                "pos": _fmt_pos(_anchor_spot(v))}
        add(v, "anchored", v.arrived + 3 * MIN, "en", s.name, {**base, "time": hm(v.berth_at), "boards": hm(ap.actual_start) if ap else hm(v.berth_at - 75 * MIN), "tugs": tugs_in},
            approved_at(v) + MIN, f"Waiting for the Port Authority: Nova proposes {b.code} at {hm(v.berth_at)}", case_open=True)
        add(v, "leaving", v.leaves_at - 25 * MIN, "en", s.name, {**base, "time": hm(v.leaves_at), "boards": hm(dp.actual_start) if dp else hm(v.leaves_at), "tugs": tugs_out},
            v.leaves_at - 22 * MIN)
        lang_mail = "it" if s.lang == "it" else "en"
        lang_wa = "es" if _u(v.ref, "walang") < 0.75 else "en"
        r = _u(v.ref, "service")
        leave_by = v.leaves_at - 45 * MIN
        if s.type not in (TANKER, LNG) and r < 0.45:
            at_ = v.berth_at + timedelta(hours=_between(0.4, 2.5, v.ref, "wa"))
            qty = int(round(min(600, max(30, s.gt / 1000 * _between(1.5, 4.0, v.ref, "q"))), -1))
            st = service_start(v, "fresh water", at_)
            en = st + timedelta(hours=service_hours("fresh water", qty))
            if en <= leave_by:
                need = _ceil_q(en + timedelta(minutes=_between(15, 45, v.ref, "need")))
                add(v, "water", at_, lang_wa, s.agency, {**base, "greeting": _greeting(lang_wa, at_), "qty": qty, "time": hm(need), "slot": _slot_text(lang_wa, st, en)},
                    at_ + timedelta(minutes=round(_between(3, 9, v.ref, "wr"))), "Waiting for Tide's check", case_open=True, service=(st, en))
        if r > 0.8 and s.type in (CRUISE, CONTAINER, RORO):
            at_ = v.berth_at + timedelta(hours=_between(0.5, 2.0, v.ref, "pv"))
            st = service_start(v, "provisions", at_)
            if st + H <= leave_by:
                add(v, "provisions", at_, lang_wa, s.agency, {**base, "time": hm(st), "slot": _slot_text(lang_wa, st, st + H)}, at_ + 6 * MIN, service=(st, st + H))
        if 0.45 <= r < 0.65:
            at_ = v.berth_at + timedelta(hours=_between(0.3, 3.0, v.ref, "ws"))
            qty = int(round(_between(6, 24, v.ref, "wq") * (3 if s.type == CRUISE else 1)))
            st = service_start(v, "waste removal", at_)
            en = st + timedelta(hours=service_hours("waste removal", qty))
            if en <= leave_by:
                add(v, "waste", at_, lang_wa, s.agency, {**base, "qty": qty, "slot": _slot_text(lang_wa, st, en)}, at_ + timedelta(minutes=round(_between(4, 15, v.ref, "wsr"))),
                    "Waiting for Tide's check", case_open=True, service=(st, en))
        if _u(v.ref, "bunker") < 0.2 and v.stay > 8 * H and s.type not in (TANKER, LNG, CRUISE):
            at_ = v.berth_at - timedelta(hours=_between(4, 10, v.ref, "bk"))
            qty = int(round(min(1500, max(150, s.dwt * _between(0.008, 0.02, v.ref, "bq"))), -1))
            bunkers.append((at_, v, qty, base, lang_mail))
        if _u(v.ref, "later") < 0.08:
            at_ = v.arrived - 3 * H
            hours = int(_between(2, 5, v.ref, "lh"))
            add(v, "later", at_, lang_mail, s.agency, {**base, "hours": hours, "time": hm(v.berth_at)},
                at_ + 2 * H + timedelta(minutes=round(_between(0, 40, v.ref, "lr"))), f"Waiting for the Port Authority: Nova proposes a new time", case_open=True)
        if v.late_in > timedelta(0):
            at_ = v.eta - timedelta(hours=_between(2, 5, v.ref, "eu"))
            add(v, "eta", at_, "en", s.agency, {**base, "eta": hm(v.arrived), "time": hm(v.berth_at)},
                v.arrived - timedelta(minutes=round(_between(30, 70, v.ref, "er"))), "Waiting for the Port Authority: Compass proposes the new ETA", case_open=True)
    barge_free = EPOCH  # one bunker barge: deliveries one after another, in the order they were asked for
    for at_, v, qty, base, lang in sorted(bunkers, key=lambda x: x[0]):
        st = max(service_start(v, "bunkers", at_), _ceil_q(barge_free))
        en = st + timedelta(hours=service_hours("bunkers", qty))
        if en > v.leaves_at - 45 * MIN:
            continue
        barge_free = en + 30 * MIN
        add(v, "bunkers", at_, lang, v.ship.agency, {**base, "qty": qty, "slot": _slot_text(lang, st, en)}, at_ + timedelta(minutes=round(_between(8, 40, v.ref, "bkr"))),
            "Waiting for Tide's check", case_open=True, service=(st, en))
    # a medical call on some days, from a ship coming in (at most one a day)
    days_used = set()
    for v in medical_calls(visits):
        day = ((v.arrived + _offset(v.arrived)).date() - EPOCH.date()).days
        if day in days_used:
            continue
        days_used.add(day)
        ap = jobs_by_ref.get(f"{v.ref}-AP")
        at_ = v.arrived - 40 * MIN
        add(v, "medical", at_, "en", v.ship.name, {"control": CONTROL, "ship": v.ship.name, "berth": v.berth.code, "pos": _fmt_pos(_toward(ANCHORAGE_SW, _DIRECTION.get(v.ship.prev, 100), 9)),
                                                    "boards": hm(ap.actual_start) if ap else hm(at_ + 30 * MIN)},
            at_ + 6 * MIN, "Beacon is opening an incident", case_open=True)
    out.sort(key=lambda m: m["received_at"], reverse=True)
    return out


# --------------------------------------------------------------------------- services and incidents
SERVICE_PROVIDERS = {
    "fresh water": ("Port water service (hydrant at the berth)", 2, 60.0, "m³"),
    "bunkers": ("MedFuel Bunkering, barge MONTSENY", 6, 300.0, "t"),
    "waste removal": ("Ecoport MARPOL reception (Annex I, IV and V)", 4, 15.0, "m³"),
    "provisions": ("Catalunya Ship Supply", 3, 0.0, "pallets"),
    "mooring": ("Barcelona Mooring Services", 1, 0.0, "lines"),
}
_SERVICE_OF = {"water": "fresh water", "bunkers": "bunkers", "waste": "waste removal", "provisions": "provisions"}
PRICES = {  # (rate per unit, fixed part, how the fixed part applies, basis)
    "fresh water": (3.10, 120.0, "plus", "3.10 EUR per m³ plus a 120 EUR connection"),
    "waste removal": (38.0, 350.0, "minimum", "38 EUR per m³ of Annex V garbage, 350 EUR minimum"),
    "provisions": (0.0, 45.0, "plus", "45 EUR quay access, goods billed by the supplier"),
    "mooring": (0.0, 410.0, "plus", "410 EUR per movement (mooring gang)"),
}


def _bunker_price(now: datetime) -> dict:
    day = ((now + _offset(now)).date() - EPOCH.date()).days
    vlsfo = round(612 * (1 + _between(-0.03, 0.03, day, "vlsfo")), 1)
    return {"VLSFO_usd_per_t": vlsfo, "MGO_usd_per_t": round(vlsfo * 1.42, 1), "barge_delivery_eur": 1450.0, "as_of": lt(now.replace(minute=0, second=0, microsecond=0))}


def _services(messages: list[dict], visits_by_ref: dict[str, Visit], now: datetime) -> list[dict]:
    out = []
    for m in messages:
        service = _SERVICE_OF.get(m["kind"])
        if not service:
            continue
        v = visits_by_ref.get(m["visit"])
        if v is None:
            continue
        qty = re.search(r"(\d[\d,.]*)\s*(m³|t\b)", m["text"])
        start, end = m["service"]
        decided = m["reply"] is not None
        status = "Requested" if not decided else "Completed" if now >= end else "In progress" if now >= start else "Scheduled"
        provider, notice_h, _, unit = SERVICE_PROVIDERS[service]
        out.append({"id": "SR-" + m["id"].split("-")[1], "ship": v.ship.name, "berth": v.berth.code, "service": service,
                    "quantity": f"{qty.group(1)} {unit}" if qty else ("3 pallets" if service == "provisions" else ""), "requested_at": lt(m["received_at"]),
                    "window": f"{lt(start)} to {hm(end)}" if decided else None, "provider": provider, "status": status,
                    "decided_by": "Tide (checks passed, booked at once)" if decided else "Tide is checking", "from_message": m["id"], "_start": start, "_end": end})
    return out


_INCIDENTS = (
    ("Mooring", "minor", "Stern line parted on {ship} at {berth} in a gust; line replaced by the mooring gang, no injuries.", "Harbour master duty officer"),
    ("Equipment", "minor", "Hoist fault on {crane} during cargo work on {ship}; crane stopped, terminal technicians on site.", "BEST terminal maintenance"),
    ("Environment", "serious", "Small oil sheen reported beside {ship} at {berth}; transfer stopped, absorbent boom deployed.", "Port environmental response team"),
    ("Security", "minor", "Unauthorised vehicle stopped at the BEST terminal gate; port police informed, driver escorted out.", "Port police"),
    ("Safety", "serious", "Crew member of {ship} injured on the gangway; treated by the ambulance team on the quay.", "Harbour master duty officer"),
    ("Navigation", "minor", "{ship} reported GNSS interference on the approach; navigated by radar and visual fixes.", "Barcelona Port Control"),
)


def _incidents(visits: list[Visit], now: datetime) -> list[dict]:
    out = []
    today = ((now + _offset(now)).date() - EPOCH.date()).days
    for day in range(today - 3, today + 1):
        for k in range(1 + (_u(day, "inc2") < 0.45)):
            wall = datetime.combine(EPOCH.date() + timedelta(days=day), datetime.min.time(), tzinfo=UTC)
            at = wall + timedelta(hours=_between(1, 23, day, k, "at")) - _offset(wall)
            if at > now:
                continue
            cat, sev, text, owner = _pick(_INCIDENTS, day, k, "kind")
            alongside = [v for v in visits if v.berth_at <= at < v.leaves_at]
            if cat == "Equipment":
                alongside = [v for v in alongside if v.cranes]
            if cat == "Navigation":
                alongside = [v for v in visits if v.arrived - 2 * H <= at < v.arrived]
            if not alongside:
                continue
            v = _pick(alongside, day, k, "ship")
            crane = CRANE_BY[v.cranes[0]].name if v.cranes else ""
            ref = f"INC-{(at + _offset(at)).strftime('%y%m%d')}-{100 + int(_u(day, k, 'ref') * 800)}"
            where = "BEST Container Terminal gate" if cat == "Security" else "Approaches" if cat == "Navigation" else v.berth.code
            out.append({"reference": ref, "reported_at": at, "category": cat, "severity": sev, "ship": None if cat == "Security" else v.ship.name, "location": where,
                        "description": text.format(ship=v.ship.name, berth=v.berth.code, crane=crane), "status": _incident_status(now - at), "owner": owner})
    seen_days = set()
    for v in medical_calls(visits):
        day = ((v.arrived + _offset(v.arrived)).date() - EPOCH.date()).days
        at = v.arrived - 34 * MIN
        if day in seen_days or at > now or at < now - 72 * H:
            seen_days.add(day)
            continue
        seen_days.add(day)
        out.append({"reference": f"INC-{(at + _offset(at)).strftime('%y%m%d')}-{100 + int(_u(day, 'medical_ref') * 800)}", "reported_at": at, "category": "Medical",
                    "severity": "major", "ship": v.ship.name, "location": f"Approaches, then {v.berth.code}",
                    "description": f"PAN-PAN from {v.ship.name}: crew member with a suspected heart attack. Priority berthing at {v.berth.code}, ambulance (112) met the ship on the quay.",
                    "status": _incident_status(now - at), "owner": "Harbour master duty officer"})
    return out


def _incident_status(age: timedelta) -> str:
    return "Reported" if age < 45 * MIN else "Under investigation" if age < 4 * H else "Actions in progress" if age < 10 * H else "Closed"


# --------------------------------------------------------------------------- what the tools change (kept while the app runs)
class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proposals: list[dict] = []
        self.replies: list[dict] = []
        self.bookings: list[dict] = []
        self.trucks: dict[str, dict] = {}
        self.incidents: list[dict] = []
        self.daily: dict[tuple[str, str], int] = {}

    def ref(self, prefix: str, now: datetime, base: int = 100) -> str:
        """The next reference of the day, e.g. PRP-261223-104."""
        day = (now + _offset(now)).strftime("%y%m%d")
        n = self.daily.get((prefix, day), 0) + 1
        self.daily[(prefix, day)] = n
        return f"{prefix}-{day}-{base + n}"


STATE = State()


@contextmanager
def scratch_state():
    """Run tools without keeping what they change (used to replay past runs)."""
    global STATE
    saved, STATE = STATE, State()
    try:
        yield
    finally:
        STATE = saved


# --------------------------------------------------------------------------- the picture
@dataclass
class Picture:
    now: datetime
    plan: Plan
    visits: list[Visit]
    jobs_by_ref: dict[str, Job]
    messages: list[dict]
    services: list[dict]
    incidents: list[dict]

    def visit_of(self, s: Ship) -> Visit | None:
        """The ship's call that matters now: in port, else the next one, else the last."""
        mine = [v for v in self.plan.visits if v.ship.name == s.name]
        live = [v for v in mine if phase_of(v, self.now) not in ("Departed", "Expected")]
        if live:
            return live[0]
        nxt = [v for v in mine if v.arrived > self.now]
        if nxt:
            return min(nxt, key=lambda v: v.arrived)
        past = [v for v in mine if v.gone_at <= self.now]
        return max(past, key=lambda v: v.gone_at) if past else None

    def jobs_of(self, v: Visit) -> list[Job]:
        return [j for k in ("AP", "AT", "DP", "DT") if (j := self.jobs_by_ref.get(f"{v.ref}-{k}"))]


@lru_cache(maxsize=32)
def _picture(minute: datetime) -> Picture:
    plan = plan_at(minute)
    visits = [v for v in plan.visits if v.gone_at > minute - 24 * H and v.eta - 12 * H < minute + 36 * H]
    jobs_by_ref = {j.ref: j for j in plan.jobs}
    messages = _messages(plan.visits, jobs_by_ref, minute)
    services = _services(messages, {v.ref: v for v in plan.visits}, minute)
    return Picture(minute, plan, visits, jobs_by_ref, messages, services, _incidents(plan.visits, minute))


def picture(now: datetime) -> Picture:
    return _picture(now.astimezone(UTC).replace(second=0, microsecond=0))


def _weather(now: datetime) -> dict:
    w = mc.weather_at(WEATHER_PORT, now)
    return {"wind_kn": w["wind_kn"], "gust_kn": w["gust_kn"], "wind_from_deg": w["wind_dir_deg"], "wave_height_m": w["wave_height_m"],
            "visibility_nm": w["visibility_nm"], "pilotage_open": w["pilotage_ok"], "big_ships_can_berth": w["pilotage_ok"] and w["gust_kn"] < BIG_SHIP_WIND_KN}


def _ship_line(v: Visit, now: datetime) -> dict:
    p = phase_of(v, now)
    out = {"ship": v.ship.name, "type": v.ship.type, "loa_m": v.ship.loa, "status": p, "berth": v.berth.code}
    if p in ("Expected", "Approaching"):
        out.update(eta=lt(v.arrived), expected_berthing=lt(v.berth_at))
    elif p in ("At anchorage", "Berthing"):
        out.update(at_anchor_since=lt(v.arrived), berthing=lt(v.berth_at), plan=decision_of(v, now))
    elif p in ("At berth", "Leaving"):
        out.update(alongside_since=lt(v.berth_at), leaves=lt(v.leaves_at))
    else:
        out.update(left=lt(v.leaves_at))
    return out


def _proposals(pic: Picture) -> list[dict]:
    """Decisions waiting for the Port Authority, each with the agent that proposes it."""
    now, out = pic.now, []
    for v in pic.visits:
        if decision_of(v, now).startswith("Proposed"):
            out.append({"agent": "Nova", "case": "Berth", "ship": v.ship.name,
                        "proposal": f"{v.berth.code} at {hm(v.berth_at)}, pilot and {len(pic.jobs_by_ref[v.ref + '-AT'].crew) if v.ref + '-AT' in pic.jobs_by_ref else 0} tugs booked with it",
                        "since": lt(v.arrived + 4 * MIN)})
        if v.overrun > timedelta(0) and v.end - 90 * MIN <= now < v.end:
            nxt = next((w for w in pic.plan.visits if w.berth is v.berth and w.start > v.start), None)
            out.append({"agent": "Nova", "case": "Longer stay", "ship": v.ship.name,
                        "proposal": f"Stay {_dur(v.overrun)} longer at {v.berth.code}, leaving {hm(v.leaves_at)}" + (f"; {nxt.ship.name} still berths at {hm(nxt.berth_at)}" if nxt else ""),
                        "since": lt(v.end - 90 * MIN)})
    for m in pic.messages:
        if m["case_open"] and m["kind"] in ("later", "eta", "medical"):
            agent = {"later": "Nova", "eta": "Compass", "medical": "Beacon"}[m["kind"]]
            case = {"later": "Another time", "eta": "New ETA", "medical": "Emergency"}[m["kind"]]
            out.append({"agent": agent, "case": case, "ship": m["ship"], "proposal": m["understood"], "since": lt(m["received_at"])})
    for c in pic.plan.conflicts:
        j = c["job"]
        if j.start - 45 * MIN <= now < j.actual_start:
            picks = [f"{(p.get('tug') or p.get('pilot'))} for {_crew_label(code)}" for code, p in _replacements(j, pic.plan, c["crews"]) if p]
            out.append({"agent": "Helm", "case": "Crew change", "ship": j.visit.ship.name,
                        "proposal": f"{_and([_crew_label(x) for x in c['crews']])} {'is' if len(c['crews']) == 1 else 'are'} still with {c['held_by'].visit.ship.name} (running {_dur(c['held_by'].shift)} late) "
                                    f"and cannot make its {j.kind} {j.part} at {hm(j.actual_start)}" + (f"; Helm proposes {_and(picks)}" if picks else ""),
                        "since": lt(j.start - 45 * MIN)})
    for s in pic.services:
        if s["status"] == "Requested":
            out.append({"agent": "Tide", "case": "Service", "ship": s["ship"], "proposal": f"{s['service']} {s['quantity']} by {s['provider']}", "since": s["requested_at"]})
    with STATE.lock:
        for p in STATE.proposals:
            if p["status"].startswith("Waiting"):
                out.append({"agent": p["agent"], "case": p["case"], "ship": p["ship"], "proposal": p["summary"], "since": p["created_at"], "id": p["id"]})
    return out


# --------------------------------------------------------------------------- tools: the port
def t_port_overview(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    lines = [(v, phase_of(v, now)) for v in pic.visits]
    in_use = {v.berth.code for v, p in lines if p in ("At berth", "Leaving")}
    closed = {b.code: why for b in BERTHS if (why := _berth_closed(b, now, now + MIN))}
    busy_tugs = {c for j in pic.plan.jobs if j.kind == "towage" and job_status(j, now) in ("In progress", "On the way") for c in j.crew}
    out_tugs = [f"{t.name} ({_maintenance_note(t.code, now)})" for t in TUGS if not _in_service(t.code, now)]
    on_duty = [p for p in PILOTS if _on_shift(p, now)]
    busy_pilots = {j.crew[0] for j in pic.plan.jobs if j.kind == "pilotage" and job_status(j, now) in ("In progress", "On the way")}
    return {
        "port": PORT_NAME, "time": f"{lt(now)} {zone(now)}", "auto_approve": AUTO_APPROVE,
        "berths": {"total": len(BERTHS), "in_use": len(in_use), "free": [b.code for b in BERTHS if b.code not in in_use and b.code not in closed],
                   "closed": [f"{k}: {v}" for k, v in closed.items()]},
        "alongside": [_ship_line(v, now) for v, p in lines if p == "At berth"],
        "moving_now": [_ship_line(v, now) for v, p in lines if p in ("Berthing", "Leaving")],
        "at_anchorage": [_ship_line(v, now) for v, p in lines if p == "At anchorage"],
        "expected_next_12h": [_ship_line(v, now) for v, p in lines if p in ("Approaching", "Expected") and v.arrived <= now + 12 * H],
        "crews": {"tugs_working": len(busy_tugs), "tugs_free": sum(1 for t in TUGS if _in_service(t.code, now)) - len(busy_tugs), "tugs_out_of_service": out_tugs,
                  "pilots_on_duty": [p.name for p in on_duty], "pilots_on_a_job": sorted(PILOT_BY[c].name for c in busy_pilots)},
        "waiting_for_the_port_authority": _proposals(pic),
        "weather": _weather(now),
    }


def t_ship_status(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic = picture(now)
    v = pic.visit_of(s)
    out = {"ship": s.particulars(), "needs": needs(s, v)}
    if v is None:
        nb = HOME_BERTH[s.name]
        out["call"] = f"No call at the {PORT_NAME} in the next 36 hours. It usually berths at {nb.code} ({nb.terminal})."
        return out
    p = phase_of(v, now)
    call = {"visit": v.ref, "status": p, "berth": v.berth.code, "terminal": v.berth.terminal, "plan": decision_of(v, now),
            "declared_eta": lt(v.eta), "at_anchorage": lt(v.arrived), "berthing": lt(v.berth_at), "leaving": lt(v.leaves_at)}
    if v.late_in:
        call["note"] = f"Arrived {_dur(v.late_in + v.wait)} after its declared ETA; berths {_dur(v.late_in)} after the plan"
    if v.overrun and now >= v.end - 90 * MIN:
        call["cargo_work"] = f"Running {_dur(v.overrun)} over the plan"
    if p == "At berth":
        done = (now - v.berth_at) / (v.leaves_at - v.berth_at)
        call["cargo_work_done_pct"] = round(100 * max(0.0, min(1.0, done)))
    if s.type == CONTAINER:
        call.update(teu_discharge=v.teu_off, teu_load=v.teu_on)
    if v.cranes:
        call["cranes"] = [CRANE_BY[c].name for c in v.cranes]
    out["call"] = call
    out["crew_jobs"] = [_job_out(j, now) for j in pic.jobs_of(v)]
    out["last_messages"] = [{"id": m["id"], "at": lt(m["received_at"]), "channel": m["channel"], "understood": m["understood"], "status": m["status"]}
                            for m in pic.messages if m["ship"] == s.name][:4]
    return out


def t_port_weather(ds, a: dict, now: datetime) -> dict:
    hours = max(0, min(int(a.get("hours_ahead") or 12), 48))
    fc = []
    for h in range(3, hours + 1, 3):
        t = now + timedelta(hours=h)
        fc.append({"time": lt(t), **_weather(t)})
    closed = next((f["time"] for f in fc if not f["big_ships_can_berth"]), None)
    return {"port": PORT_NAME, "time": lt(now), "now": _weather(now), "forecast": fc,
            "limits": {"pilotage": f"wind below {WEATHER_PORT['limit_wind_kn']:g} kn and swell below {WEATHER_PORT['limit_wave_m']:g} m",
                       "big_ships": f"ships of {BIG_SHIP_LOA_M:g} m and more berth only with gusts below {BIG_SHIP_WIND_KN:g} kn"},
            "first_time_big_ships_cannot_berth": closed}


# --------------------------------------------------------------------------- tools: Nova, the berth planner
def _busy(b: Berth, plan: Plan, skip: Visit | None = None) -> list[tuple[datetime, datetime, Visit]]:
    return sorted((v.berth_at, v.leaves_at, v) for v in plan.visits if v.berth is b and v is not skip)


def _free_from(b: Berth, plan: Plan, ready: datetime, stay: timedelta, skip: Visit | None = None, horizon: timedelta = 48 * H) -> datetime | None:
    start = ready
    for s, e, _ in _busy(b, plan, skip):
        if e + TURNAROUND <= start:
            continue
        if s - TURNAROUND >= start + stay:
            break
        start = max(start, e + TURNAROUND)
    for _ in range(12):  # a closed berth waits for the closure to end
        if not _berth_closed(b, start, start + stay):
            break
        start += timedelta(hours=1)
    return start if start - ready <= horizon else None


def _crews_free(plan: Plan, s: Ship, at: datetime, skip: Visit | None = None) -> dict:
    """The tugs and the pilot free to berth (or unberth) a ship at a time; the ship's own bookings do not count as busy."""
    tugs_needed, pull = required_tugs(s.loa, s.hazardous), min_pull_t(s)
    jobs = [j for j in plan.jobs if skip is None or j.visit.ref != skip.ref]
    busy = {c for j in jobs if j.kind == "towage" and j.actual_start - 20 * MIN < at and j.actual_end + 10 * MIN > at - 45 * MIN for c in j.crew}
    free = sorted((t for t in TUGS if _in_service(t.code, at) and t.code not in busy), key=lambda t: (t.company != s.towage_contract, -t.pull_t))
    pick = free[:tugs_needed]
    if sum(t.pull_t for t in pick) < pull:
        pick = sorted(free, key=lambda t: -t.pull_t)[:tugs_needed]
    cert = pilot_certificate(s)
    boards = at - 75 * MIN
    pbusy = {j.crew[0]: j for j in jobs if j.kind == "pilotage" and j.actual_start - 15 * MIN < at and j.actual_end + 15 * MIN > boards}
    able = [p for p in PILOTS if cert in p.certificates]
    ready = sorted((p for p in able if p.code not in pbusy), key=lambda p: (not _on_shift(p, boards), len(p.certificates)))
    if ready:
        p = ready[0]
        pilot, pilot_free = p.name + ("" if _on_shift(p, boards) else " (call-out from the off-duty shift)"), True
    else:
        p = min(able, key=lambda p: pbusy[p.code].actual_end)
        pilot, pilot_free = f"{p.name} (free from {hm(pbusy[p.code].actual_end + 15 * MIN)})", False
    return {"tugs": [t.name for t in pick] if tugs_needed else [], "tugs_ok": len(pick) >= tugs_needed and sum(t.pull_t for t in pick) >= pull,
            "pilot": pilot, "pilot_free": pilot_free, "pilot_on_duty": pilot_free and _on_shift(p, boards)}


def _options(s: Ship, v: Visit | None, plan: Plan, now: datetime, ready: datetime, stay: timedelta, wanted: datetime | None) -> tuple[list[dict], list[dict]]:
    opts, unsuitable = [], []
    for b in BERTHS:
        why = fits(s, b)
        if why:
            unsuitable.append({"berth": b.code, "why_not": "; ".join(why)})
            continue
        start = _free_from(b, plan, max(ready, wanted or ready), stay, skip=v)
        if start is None:
            unsuitable.append({"berth": b.code, "why_not": "not free for the whole stay in the next 48 hours"})
            continue
        crews = _crews_free(plan, s, start, v)
        wait = start - ready
        score = _mins(wait) + (2 * abs(_mins(start - wanted)) if wanted else 0) + (b.max_loa_m - s.loa) / 10 + (0 if crews["tugs_ok"] and crews["pilot_free"] else 45)
        opts.append({"berth": b.code, "terminal": b.terminal, "berthing": lt(start), "leaving": lt(start + stay), "waiting": _dur(wait) if wait > timedelta(0) else "none",
                     "berth_fit": f"{b.max_loa_m:g} m / {b.depth_m:g} m for a {s.loa:g} m ship drawing {s.draft:g} m",
                     "tugs": crews["tugs"], "tugs_available": crews["tugs_ok"], "pilot": crews["pilot"],
                     "current_plan": bool(v and v.berth is b and abs(_mins(start - v.berth_at)) <= 15), "_score": score, "_start": start})
    opts.sort(key=lambda o: o["_score"])
    for i, o in enumerate(opts):
        o["option"] = "ABCDEFG"[i]
    return opts, unsuitable


def t_berth_schedule(ds, a: dict, now: datetime) -> dict:
    hours = max(4, min(int(a.get("hours_ahead") or 24), 48))
    only = find_berth(a["berth"]) if a.get("berth") else None
    plan, end = plan_at(now), now + timedelta(hours=hours)
    rows = []
    for b in BERTHS:
        if only and b is not only:
            continue
        book, occ = [], None
        for s_, e_, v in _busy(b, plan):
            if e_ > now and s_ < end:
                p = phase_of(v, now)
                if p in ("At berth", "Leaving"):
                    occ = v
                book.append({"ship": v.ship.name, "loa_m": v.ship.loa, "berthing": lt(s_), "leaving": lt(e_), "status": p,
                             "plan": "Alongside" if p in ("At berth", "Leaving") else decision_of(v, now)})
        closed_now = _berth_closed(b, now, now + MIN)
        rows.append({"berth": b.code, "terminal": b.terminal, "takes": b.kind, "max_loa_m": b.max_loa_m, "depth_m": b.depth_m,
                     "now": f"{occ.ship.name} alongside until {hm(occ.leaves_at)}" if occ else (f"Closed: {closed_now}" if closed_now else "Free"),
                     "closure": _berth_closed(b, now, end), "bookings": book})
    return {"port": PORT_NAME, "from": lt(now), "to": lt(end), "berths": rows}


def t_berth_options(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    plan = plan_at(now)
    v = picture(now).visit_of(s)
    if v and phase_of(v, now) in ("At berth", "Leaving"):
        ready = v.leaves_at + TURNAROUND
        note = f"{s.name} is alongside {v.berth.code}; these options are for a move after it leaves its berth."
    else:
        base = v.arrived if v else now
        ready = max(now, base) + PASSAGE
        note = None
        if v and phase_of(v, now) in ("Expected", "Approaching", "At anchorage") and v.start > ready:
            note = f"The terminal's berthing window for this call opens at {hm(v.start)} (cargo and gangs booked for then): the ship cannot berth earlier."
            ready = v.start
    stay = timedelta(hours=float(a["stay_hours"])) if a.get("stay_hours") else (v.stay if v else timedelta(hours=needs(s)["usual_hours_alongside"] if isinstance(needs(s)["usual_hours_alongside"], int) else 14))
    wanted = parse_time(a.get("from_time"), now)
    opts, unsuitable = _options(s, v, plan, now, ready, stay, wanted)
    out = {"ship": s.name, "needs": needs(s, v), "ready_to_berth_from": lt(ready), "stay": _dur(stay), "requested_time": lt(wanted) if wanted else None,
           "options": [{k: o[k] for k in o if not k.startswith("_")} for o in opts[:5]], "berths_that_do_not_fit": unsuitable,
           "how_ranked": "least waiting first, then closest to the requested time, then the tightest berth that fits (keeps big berths for big ships), with tugs and a pilot free",
           "note": "Only these checked options can be proposed. Nothing is booked until the Port Authority approves."}
    if note:
        out["context"] = note
    if v:
        out["current_plan"] = {"berth": v.berth.code, "berthing": lt(v.berth_at), "status": decision_of(v, now)}
    return out


def t_propose_berth_plan(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    b = find_berth(a["berth"])
    why = fits(s, b)
    if why:
        raise ToolError(f"{b.code} is not an option for {s.name}: {'; '.join(why)}. Use acq_berth_options for the checked options.")
    plan = plan_at(now)
    v = picture(now).visit_of(s)
    ready = max(now, v.arrived if v else now) + PASSAGE
    if v and phase_of(v, now) in ("Expected", "Approaching", "At anchorage"):
        ready = max(ready, v.start)  # not before the terminal's berthing window for the call
    stay = timedelta(hours=float(a["stay_hours"])) if a.get("stay_hours") else (v.stay if v else timedelta(hours=14))
    wanted = parse_time(a.get("berthing_time"), now)
    start = _free_from(b, plan, max(ready, wanted or ready), stay, skip=v)
    if start is None:
        raise ToolError(f"{b.code} is not free for {s.name}'s stay in the next 48 hours. Use acq_berth_options.")
    if wanted and abs(_mins(start - wanted)) > 10:
        raise ToolError(f"{b.code} is not free at {hm(wanted)} for {_dur(stay)}; the earliest checked time there is {hm(start)}.")
    crews = _crews_free(plan, s, start, v)
    with STATE.lock:
        pid = STATE.ref("PRP", now)
        rec = {"id": pid, "agent": "Nova", "case": "Berth", "ship": s.name, "summary": f"{b.code} at {hm(start)} for {_dur(stay)}",
               "created_at": lt(now), "status": "Waiting for the Port Authority" if not AUTO_APPROVE else "Approved by the agent (auto-approve on)"}
        STATE.proposals.append(rec)
    return {"proposal": pid, "ship": s.name, "berth": b.code, "terminal": b.terminal, "berthing": lt(start), "leaving": lt(start + stay),
            "pilot": crews["pilot"], "tugs": crews["tugs"], "cranes": [CRANE_BY[c].name for c in (v.cranes if v and v.berth is b and v.cranes else b.cranes[:3])] if s.type in (CONTAINER, BULK, GENERAL) else [],
            "reason": a.get("reason") or "", "status": rec["status"], "other_ships_moved": [],
            "next": f"When the Port Authority approves, the berth, pilot and tugs are booked in one go and Echo tells {s.name} in {LANGUAGES[s.lang]}."}


def t_stay_change_impact(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    change = str(a.get("change") or "").lower().replace(" ", "_")
    if change not in ("extend_stay", "finish_early", "arrive_later"):
        raise ToolError("change must be extend_stay, finish_early or arrive_later.")
    minutes = int(float(a.get("minutes") or 0) or float(a.get("hours") or 0) * 60)
    if minutes <= 0:
        raise ToolError("Give how much: minutes (or hours), more than zero.")
    pic, plan = picture(now), plan_at(now)
    v = pic.visit_of(s)
    if v is None:
        raise ToolError(f"{s.name} has no call in the next 36 hours.")
    delta = timedelta(minutes=minutes)
    later = [w for w in plan.visits if w.berth is v.berth and w.berth_at > v.berth_at]
    nxt = min(later, key=lambda w: w.berth_at) if later else None
    out = {"ship": s.name, "berth": v.berth.code, "change": change.replace("_", " "), "by": _dur(delta)}
    if change == "finish_early":
        free = v.leaves_at - delta
        waiting = [w for w in pic.visits if phase_of(w, now) == "At anchorage" and w is not v and not fits(w.ship, v.berth)]
        gain = [{"ship": w.ship.name, "could_berth": lt(max(free + TURNAROUND, now + PASSAGE)), "saves": _dur(w.berth_at - max(free + TURNAROUND, now + PASSAGE))}
                for w in waiting if w.berth_at > max(free + TURNAROUND, now + PASSAGE)]
        out.update(new_leaving=lt(free), berth_free_from=lt(free + TURNAROUND), departure_crew=_crews_free(plan, s, free, v),
                   ships_that_could_come_in_earlier=gain[:3], recommendation=("Nova proposes moving " + gain[0]["ship"] + " in earlier" if gain else "No waiting ship can use the time; the berth stays free."))
        return out
    if change == "extend_stay":
        new_leave = v.leaves_at + delta
        out.update(new_leaving=lt(new_leave), departure_crew=_crews_free(plan, s, new_leave, v))
    else:
        new_start = v.berth_at + delta
        new_leave = v.leaves_at + delta
        out.update(new_berthing=lt(new_start), new_leaving=lt(new_leave), arrival_crew=_crews_free(plan, s, new_start, v))
    opts = []
    if nxt is None or new_leave + TURNAROUND <= nxt.berth_at:
        opts.append({"option": "A", "what": f"{s.name} keeps {v.berth.code}" + (f"; {nxt.ship.name} still berths at {hm(nxt.berth_at)}" if nxt else ""), "other_ships": "none affected"})
    else:
        wait = new_leave + TURNAROUND - nxt.berth_at
        opts.append({"option": "A", "what": f"{s.name} keeps {v.berth.code}; {nxt.ship.name} berths {_dur(wait)} later, at {hm(nxt.berth_at + wait)}",
                     "other_ships": [{"ship": nxt.ship.name, "waits": _dur(wait)}]})
        for b in BERTHS:
            if b is v.berth or fits(nxt.ship, b):
                continue
            st = _free_from(b, plan, nxt.berth_at, nxt.stay, skip=nxt, horizon=3 * H)
            if st is not None and st - nxt.berth_at <= 30 * MIN:
                opts.append({"option": "B", "what": f"{s.name} keeps {v.berth.code}; {nxt.ship.name} goes to {b.code} at {hm(st)} instead",
                             "other_ships": [{"ship": nxt.ship.name, "moves_to": b.code, "waits": _dur(st - nxt.berth_at)}]})
                break
        if change == "arrive_later":
            for b in BERTHS:
                if b is v.berth or fits(s, b):
                    continue
                st = _free_from(b, plan, v.berth_at + delta, v.stay, skip=v, horizon=4 * H)
                if st is not None:
                    opts.append({"option": chr(ord("A") + len(opts)), "what": f"{s.name} berths at {b.code} at {hm(st)}; nobody else moves", "other_ships": "none affected"})
                    break
    out["options"] = opts
    out["recommendation"] = min(opts, key=lambda o: 0 if o["other_ships"] == "none affected" else 1)["option"]
    out["note"] = "Nothing changes until the Port Authority approves. Echo then tells every ship affected, in its own language."
    return out


def t_open_proposals(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    items = _proposals(pic)
    agent = str(a.get("agent") or "").strip().lower()
    if agent:
        items = [p for p in items if p["agent"].lower() == agent]
    return {"time": lt(now), "auto_approve": AUTO_APPROVE, "count": len(items), "waiting": items,
            "how": "Each agent proposes; the Port Authority approves with one click. Approval books every change at once and Echo tells each ship."}


# --------------------------------------------------------------------------- tools: Helm, the crew dispatcher
def t_crew_board(ds, a: dict, now: datetime) -> dict:
    kind = str(a.get("kind") or "all").lower()
    pic = picture(now)
    mine: dict[str, list[Job]] = {}
    for j in pic.plan.jobs:
        for c in j.crew:
            mine.setdefault(c, []).append(j)

    def doing(code: str) -> tuple[str, dict | None]:
        jobs = sorted(mine.get(code, []), key=lambda j: j.actual_start)
        cur = next((j for j in jobs if j.actual_start - 30 * MIN <= now < j.actual_end), None)
        nxt = next((j for j in jobs if j.actual_start - 30 * MIN > now), None)
        state = f"{job_status(cur, now)}: {cur.kind} {cur.part} of {cur.visit.ship.name} until {hm(cur.actual_end)}" if cur else "Free"
        return state, ({"ship": nxt.visit.ship.name, "job": f"{nxt.kind} {nxt.part}", "at": lt(nxt.actual_start)} if nxt else None)

    out: dict[str, Any] = {"time": lt(now)}
    if kind in ("all", "tugs", "tug"):
        rows = []
        for t in TUGS:
            if not _in_service(t.code, now):
                rows.append({"tug": t.name, "company": t.company, "bollard_pull_t": t.pull_t, "now": f"Out of service: {_maintenance_note(t.code, now)}"})
                continue
            state, nxt = doing(t.code)
            rows.append({"tug": t.name, "company": t.company, "bollard_pull_t": t.pull_t, "now": state, "next": nxt})
        out["tugs"] = rows
    if kind in ("all", "pilots", "pilot"):
        rows = []
        for p in PILOTS:
            state, nxt = doing(p.code)
            rows.append({"pilot": p.name, "certificates": list(p.certificates), "shift": "06:00-18:00" if p.shift == "A" else "18:00-06:00",
                         "on_duty": _on_shift(p, now), "now": state, "next": nxt})
        out["pilots"] = rows
    if kind in ("all", "cranes", "crane"):
        rows = []
        for c in CRANES:
            if not _in_service(c.code, now):
                rows.append({"crane": c.name, "terminal": c.terminal, "now": f"Out of service: {_maintenance_note(c.code, now)}"})
                continue
            v = next((v for v in pic.visits if c.code in v.cranes and v.berth_at + 30 * MIN <= now < v.leaves_at - 30 * MIN), None)
            rows.append({"crane": c.name, "terminal": c.terminal, "type": c.type, "now": f"Working {v.ship.name} at {v.berth.code} until about {hm(v.leaves_at - 30 * MIN)}" if v else "Idle"})
        out["cranes"] = rows
    return out


def t_ship_crew_jobs(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic = picture(now)
    v = pic.visit_of(s)
    if v is None:
        raise ToolError(f"{s.name} has no call in the next 36 hours, so no crew jobs.")
    return {"ship": s.name, "berth": v.berth.code, "status": phase_of(v, now), "needs": {k: needs(s)[k] for k in ("tugs", "min_bollard_pull_t", "pilot_certificate", "towage_contract")},
            "jobs": [_job_out(j, now) for j in pic.jobs_of(v)], "cranes": [CRANE_BY[c].name for c in v.cranes]}


def _candidates(job: Job, plan: Plan, exclude: set[str]) -> list[dict]:
    t0, t1 = job.actual_start, job.actual_end
    busy = {c for j in plan.jobs if j is not job and j.actual_start - 15 * MIN < t1 and j.actual_end + 15 * MIN > t0 for c in j.crew}
    out = []
    if job.kind == "towage":
        for t in sorted(TUGS, key=lambda t: (t.company != job.visit.ship.towage_contract, -t.pull_t)):
            if t.code in exclude or t.code in busy or not _in_service(t.code, t0):
                continue
            out.append({"tug": t.name, "company": t.company, "bollard_pull_t": t.pull_t, "why": ("contract company, " if t.company == job.visit.ship.towage_contract else "") + "free at the tug base"})
    else:
        for p in sorted(PILOTS, key=lambda p: (not _on_shift(p, t0), len(p.certificates))):
            if p.code in exclude or p.code in busy or job.cert not in p.certificates:
                continue
            out.append({"pilot": p.name, "certificates": list(p.certificates), "why": ("on duty" if _on_shift(p, t0) else "off duty: call-out") + f", holds {job.cert}"})
    return out


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _replacements(job: Job, plan: Plan, held: list[str]) -> list[tuple[str, dict | None]]:
    """For each crew held up, the best free one to take its place (each a different one; the tugs keep enough pull)."""
    cands = _candidates(job, plan, set(job.crew))
    total = sum(TUG_BY[c].pull_t for c in job.crew) if job.kind == "towage" else 0.0
    out, used = [], set()
    for code in held:
        pick = None
        for c in cands:
            name = c.get("tug") or c.get("pilot")
            if name in used:
                continue
            if job.kind == "towage":
                after = total - TUG_BY[code].pull_t + c["bollard_pull_t"]
                if after < job.pull:
                    continue
                total = after
            pick = c
            used.add(name)
            break
        out.append((code, pick))
    return out


def t_crew_replacements(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    part = str(a.get("part") or "").lower() or None
    pic, plan = picture(now), plan_at(now)
    v = pic.visit_of(s)
    if v is None:
        raise ToolError(f"{s.name} has no call in the next 36 hours.")
    crews = [_crew_ref(x.strip()) for x in re.split(r",|&|\band\b", str(a.get("crew") or "")) if x.strip()]
    jobs = [j for j in pic.jobs_of(v) if (part is None or j.part == part) and all(c in j.crew for c in crews) and job_status(j, now) != "Done"]
    if not jobs:
        raise ToolError(f"No open job for {s.name}" + (f" with {_and([_crew_label(c) for c in crews])}" if crews else "") + (f" on its {part}" if part else "") + ".")
    j = jobs[0]
    cands = _candidates(j, plan, set(j.crew))
    out = {"ship": s.name, "job": _job_out(j, now), "replacing": [_crew_label(c) for c in crews] or None, "reason": a.get("reason") or None, "candidates": cands[:5]}
    picks = [(code, p) for code, p in _replacements(j, plan, crews)] if crews else ([(None, cands[0])] if cands else [])
    named = [((p.get("tug") or p.get("pilot")), code) for code, p in picks if p]
    if named and len(named) == len(picks):
        parts = [f"{who} takes {_crew_label(code)}'s place" if code else f"{who} takes the job" for who, code in named]
        out["proposal"] = f"{_and(parts)} on {s.name}'s {j.kind} {j.part} at {hm(j.actual_start)}"
        with STATE.lock:
            pid = STATE.ref("CRW", now)
            STATE.proposals.append({"id": pid, "agent": "Helm", "case": "Crew change", "ship": s.name, "summary": out["proposal"], "created_at": lt(now),
                                    "status": "Waiting for the Port Authority"})
        out["proposal_id"] = pid
        out["status"] = "Waiting for the Port Authority"
    else:
        out["proposal"] = "Nobody suitable is free for that window: the job moves to the next crew to come free, and the ship's berthing time moves with it."
    return out


def t_crew_change_requests(ds, a: dict, now: datetime) -> dict:
    pic, plan = picture(now), plan_at(now)
    rows = []
    for c in plan.conflicts:
        j, held = c["job"], c["held_by"]
        raised = j.start - 45 * MIN
        if raised > now or j.actual_end < now - 24 * H:
            continue
        picks = _replacements(j, plan, c["crews"])
        sugg = [f"{(p.get('tug') or p.get('pilot'))} for {_crew_label(code)}" for code, p in picks if p]
        complete = len(sugg) == len(picks)
        open_ = now < j.actual_start
        rows.append({"id": "CR-" + hashlib.blake2b(j.ref.encode(), digest_size=2).hexdigest().upper(), "crews": [_crew_label(x) for x in c["crews"]],
                     "companies": sorted({TUG_BY[x].company if x in TUG_BY else "Barcelona Pilots" for x in c["crews"]}), "raised_at": lt(raised),
                     "job": f"{j.kind} {j.part} of {j.visit.ship.name} at {hm(j.actual_start)}",
                     "reason": f"Still with {held.visit.ship.name}, which is running {_dur(held.shift)} late", "suggested": sugg,
                     "status": (f"Open: Helm proposes {_and(sugg)}" if complete else "Open: not enough free crews, the job waits") if open_
                     else (f"Done: {_and(sugg)} took the job" if complete else "Done: the job started late")})
    return {"time": lt(now), "requests": rows, "rule": "A crew never leaves a ship half way; when it is held up, another free crew takes its next job."}


# --------------------------------------------------------------------------- tools: Echo, ship communications
def t_message_inbox(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    items = pic.messages
    if a.get("channel"):
        ch = str(a["channel"]).lower()
        items = [m for m in items if ch in m["channel"].lower()]
    if a.get("ship"):
        s = find_ship(a["ship"])
        items = [m for m in items if m["ship"] == s.name]
    limit = max(1, min(int(a.get("limit") or 12), 30))
    out = []
    for m in items[:limit]:
        out.append({"id": m["id"], "received": lt(m["received_at"]), "channel": m["channel"], "from": m["from"], "ship": m["ship"], "language": m["language"],
                    "text": m["text"], "understood": m["understood"], "handled_by": m["handled_by"], "status": m["status"]})
    waiting = sum(1 for m in items if m["reply"] is None)
    return {"time": lt(now), "messages": out, "shown": len(out), "in_the_last_30_hours": len(items), "waiting_for_an_answer": waiting}


def t_vhf_transcript(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    mid = str(a["message_id"]).strip().upper()
    m = next((x for x in pic.messages if x["id"] == mid), None)
    if m is None:
        raise ToolError(f"No message {mid} in the last 30 hours. Use acq_message_inbox for the ids.")
    if not m["channel"].startswith("VHF"):
        raise ToolError(f"{mid} came by {m['channel']}, not VHF: its text is in the inbox.")
    segs, t = [], 0.0
    for sentence in re.split(r"(?<=[.!?])\s+", m["text"]):
        segs.append({"from_s": round(t, 1), "speaker": m["ship"], "text": sentence})
        t += max(1.6, len(sentence) / 14)
    if m["reply"]:
        t += 4.0
        for sentence in re.split(r"(?<=[.!?])\s+", m["reply"]):
            segs.append({"from_s": round(t, 1), "speaker": CONTROL, "text": sentence})
            t += max(1.6, len(sentence) / 14)
    return {"id": mid, "channel": m["channel"], "recorded": lt(m["received_at"]), "duration_s": round(t, 1), "language": m["language"],
            "confidence": round(_between(0.91, 0.98, mid, "conf"), 2), "segments": segs, "understood": m["understood"], "handled_by": m["handled_by"]}


def t_ship_conversation(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic = picture(now)
    v = pic.visit_of(s)
    rows = []
    for m in reversed([x for x in pic.messages if x["ship"] == s.name]):
        rows.append({"at": lt(m["received_at"]), "from": m["from"], "channel": m["channel"], "text": m["text"]})
        if m["reply"]:
            rows.append({"at": lt(m["replied_at"]), "from": CONTROL, "channel": m["channel"], "text": m["reply"]})
    with STATE.lock:
        rows += [{"at": r["at"], "from": CONTROL, "channel": r["channel"], "text": r["text"], "status": r["status"]} for r in STATE.replies if r["ship"] == s.name]
    return {"ship": s.name, "master_language": LANGUAGES[s.lang], "agency": s.agency, "call": _ship_line(v, now) if v else None, "conversation": rows[-14:]}


def t_send_reply(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    text = str(a.get("text") or "").strip()
    if len(text) < 2:
        raise ToolError("Write the reply's text.")
    channel = str(a.get("channel") or "").strip() or ("VHF 12" if len(text) < 260 else "Email")
    lang = str(a.get("language") or "").strip() or LANGUAGES[s.lang]
    now_send = str(a.get("send_now")).lower() in ("true", "1", "yes")
    with STATE.lock:
        ref = STATE.ref("OUT", now)
        rec = {"id": ref, "ship": s.name, "channel": channel, "language": lang, "text": text, "at": lt(now),
               "status": "Sent" if now_send else "Draft, waiting for port control to send"}
        STATE.replies.append(rec)
    return {**rec, "to": s.name if channel.startswith("VHF") else s.agency,
            "note": "Routine acknowledgements may go at once; anything that commits the port (a berth, a time, a service) waits for port control."}


# --------------------------------------------------------------------------- tools: Compass, traffic control
def _position(v: Visit, now: datetime) -> tuple[float, float, float, float] | None:
    """Where AIS shows the ship: latitude, longitude, speed (kn) and course."""
    p, s, b = phase_of(v, now), v.ship, v.berth
    come = _DIRECTION.get(s.prev, 100)
    go = _DIRECTION.get(s.next, 200)
    spot = _anchor_spot(v)
    if p == "Expected":
        nm = SPEED_KN[s.type] * (v.arrived - now).total_seconds() / 3600
        if nm > 160:
            return None
        lat, lon = _toward(spot, come, nm)
        return lat, lon, SPEED_KN[s.type], (come + 180) % 360
    if p == "Approaching":
        nm = SPEED_KN[s.type] * (v.arrived - now).total_seconds() / 3600
        lat, lon = _toward(spot, come, nm)
        return lat, lon, round(SPEED_KN[s.type] * (0.6 + 0.4 * min(1.0, nm / 20)), 1), (come + 180) % 360
    if p == "At anchorage":
        return spot[0], spot[1], 0.1, round(_between(0, 359, v.ref, "hdg"))
    if p == "Berthing":
        f = 1 - (v.berth_at - now) / PASSAGE
        lat, lon, crs = _along([spot, OFFING[b.entrance], ENTRANCES[b.entrance], b.pos], f)
        return lat, lon, round(6.0 - 4.5 * f, 1), crs
    if p == "At berth":
        return b.lat, b.lon, 0.0, round(_between(0, 359, b.code, "hdg"))
    if p == "Leaving":
        f = (now - v.leaves_at) / H
        exit_pt = _toward(OFFING[b.entrance], go, 4)
        lat, lon, crs = _along([b.pos, ENTRANCES[b.entrance], OFFING[b.entrance], exit_pt], f)
        return lat, lon, round(2.0 + 8.0 * f, 1), crs
    nm = SPEED_KN[s.type] * (now - v.gone_at).total_seconds() / 3600 + 4
    if nm > 60:
        return None
    lat, lon = _toward(OFFING[b.entrance], go, nm)
    return lat, lon, SPEED_KN[s.type], go


def t_traffic_picture(ds, a: dict, now: datetime) -> dict:
    area = str(a.get("area") or "all").lower()
    pic = picture(now)
    groups: dict[str, list] = {"approaches": [], "anchorage": [], "harbour": [], "alongside": [], "outbound": []}
    for v in pic.visits:
        pos = _position(v, now)
        if pos is None:
            continue
        p = phase_of(v, now)
        g = {"Expected": "approaches", "Approaching": "approaches", "At anchorage": "anchorage", "Berthing": "harbour", "Leaving": "harbour",
             "At berth": "alongside", "Departed": "outbound"}[p]
        lat, lon, sog, cog = pos
        row = {"ship": v.ship.name, "mmsi": v.ship.mmsi, "type": v.ship.type, "loa_m": v.ship.loa, "status": p, "lat": lat, "lon": lon, "speed_kn": sog, "course_deg": round(cog),
               "to_entrance_nm": round(_dist_nm((lat, lon), ENTRANCES[v.berth.entrance]), 1), "ais_age_s": int(_between(2, 9, v.ref, now.minute))}
        if g == "approaches":
            row.update(eta_anchorage=lt(v.arrived), from_port=v.ship.prev)
        elif g == "anchorage":
            row.update(at_anchor_since=lt(v.arrived), berthing=lt(v.berth_at))
        elif g == "harbour":
            row.update(berth=v.berth.code, entrance=v.berth.entrance)
        elif g == "outbound":
            row.update(bound_for=v.ship.next)
        else:
            row.update(berth=v.berth.code)
        groups[g].append(row)
    if area != "all":
        groups = {k: v for k, v in groups.items() if k.startswith(area[:5])}
    return {"time": lt(now), "source": "AIS, terrestrial and satellite", **groups, "counts": {k: len(v) for k, v in groups.items()}}


def t_eta_check(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic = picture(now)
    v = pic.visit_of(s)
    if v is None:
        raise ToolError(f"{s.name} has no call in the next 36 hours.")
    p = phase_of(v, now)
    if p not in ("Expected", "Approaching"):
        return {"ship": s.name, "status": p, "message": f"{s.name} is already {p.lower()} ({_ship_line(v, now)})."}
    pos = _position(v, now)
    dev = _mins(v.arrived - v.eta)
    holds = v.late_in == timedelta(0)
    out = {"ship": s.name, "declared_eta": lt(v.eta), "predicted_arrival": lt(v.arrived), "deviation_min": dev,
           "from_ais": {"lat": pos[0], "lon": pos[1], "speed_kn": pos[2], "distance_nm": round(_dist_nm(pos[:2], _anchor_spot(v)), 1)} if pos else "beyond AIS range",
           "berth_slot": f"{v.berth.code} at {hm(v.start)}", "slot_holds": holds}
    if holds:
        out["assessment"] = "On time for its slot" if abs(dev) <= 15 else f"{abs(dev)} min {'late' if dev > 0 else 'early'}, still in time for its slot"
    else:
        out["assessment"] = f"Too late for its slot: it can berth at {hm(v.berth_at)} at the earliest ({_dur(v.late_in)} after the plan)"
        out["proposal"] = f"Compass proposes the new ETA {hm(v.arrived)}; Nova moves the berthing to {hm(v.berth_at)} (nobody else moves)"
    return out


def t_departure_clearance(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic = picture(now)
    v = pic.visit_of(s)
    if v is None or phase_of(v, now) not in ("At berth", "Leaving"):
        raise ToolError(f"{s.name} is not alongside, so there is no departure to clear." if v is None else f"{s.name} is {phase_of(v, now).lower()}, not alongside.")
    dp, dt = pic.jobs_by_ref.get(f"{v.ref}-DP"), pic.jobs_by_ref.get(f"{v.ref}-DT")
    done = (now - v.berth_at) / (v.leaves_at - v.berth_at)
    w = _weather(v.leaves_at)
    papers = _u(v.ref, "papers") < 0.85 or now >= v.leaves_at - 45 * MIN
    crossing = [x for x in pic.visits if x is not v and x.berth.entrance == v.berth.entrance and abs(_mins(x.berth_at - PASSAGE / 2 - v.leaves_at)) < 20 and x.ship.loa >= 250 and v.ship.loa >= 250]
    checks = [
        {"check": "Cargo work", "ok": done >= 0.9, "detail": f"{round(100 * min(1.0, done))}% done, finishing about {hm(v.leaves_at - 15 * MIN)}"},
        {"check": "Pilot", "ok": bool(dp), "detail": f"{_crew_label(dp.crew[0])} boards at {hm(dp.actual_start)}" if dp else "none booked"},
        {"check": "Tugs", "ok": True if dt is None else bool(dt.crew), "detail": "none needed" if dt is None else f"{', '.join(_crew_label(c) for c in dt.crew)} at {hm(dt.actual_start)}"},
        {"check": "Port clearance (departure papers)", "ok": papers, "detail": "issued" if papers else f"waiting for {s.agency}"},
        {"check": "Channel", "ok": not crossing, "detail": "clear" if not crossing else f"{crossing[0].ship.name} comes in through the {v.berth.entrance} entrance at the same time: one big ship at a time"},
        {"check": "Weather", "ok": w["pilotage_open"] and (s.loa < BIG_SHIP_LOA_M or w["big_ships_can_berth"]), "detail": f"wind {w['wind_kn']} kn, gusts {w['gust_kn']} kn, swell {w['wave_height_m']} m"},
    ]
    clear = all(c["ok"] for c in checks if c["check"] != "Cargo work") and (done >= 0.9 or now >= v.leaves_at - 40 * MIN)
    return {"ship": s.name, "berth": v.berth.code, "planned_departure": lt(v.leaves_at), "checks": checks,
            "result": f"Clear to sail at {hm(v.leaves_at)} by the {v.berth.entrance} entrance" if clear else "Hold: " + "; ".join(c["detail"] for c in checks if not c["ok"])}


def t_channel_movements(ds, a: dict, now: datetime) -> dict:
    hours = max(1, min(int(a.get("hours_ahead") or 6), 24))
    pic = picture(now)
    moves = []
    for v in pic.plan.visits:
        t_in = v.berth_at - PASSAGE / 2
        t_out = v.leaves_at + 15 * MIN
        if now - 10 * MIN <= t_in <= now + timedelta(hours=hours) and phase_of(v, now) not in ("At berth", "Leaving", "Departed"):
            moves.append({"time": t_in, "ship": v.ship.name, "direction": "in", "entrance": v.berth.entrance, "loa_m": v.ship.loa, "berth": v.berth.code})
        if now - 10 * MIN <= t_out <= now + timedelta(hours=hours) and phase_of(v, now) != "Departed":
            moves.append({"time": t_out, "ship": v.ship.name, "direction": "out", "entrance": v.berth.entrance, "loa_m": v.ship.loa, "berth": v.berth.code})
    moves.sort(key=lambda m: m["time"])
    conflicts = []
    for x, y in zip(moves, moves[1:]):
        if x["entrance"] == y["entrance"] == "south" and x["loa_m"] >= 250 and y["loa_m"] >= 250 and y["time"] - x["time"] < 20 * MIN:
            first, second = (x, y) if x["direction"] == "out" else (y, x)
            conflicts.append({"ships": [x["ship"], y["ship"]], "at": hm(x["time"]),
                              "suggestion": f"Let {first['ship']} go out first; {second['ship']} {'waits at the anchorage' if second['direction'] == 'in' else 'stays at its berth'} about {20 - _mins(y['time'] - x['time'])} min"})
    return {"from": lt(now), "to": lt(now + timedelta(hours=hours)), "rule": "The inner main channel takes one ship of 250 m or more at a time",
            "movements": [{**m, "time": lt(m["time"])} for m in moves], "conflicts": conflicts}


# --------------------------------------------------------------------------- tools: Beacon, the safety officer
_NOTIFY = {"minor": ["Harbour master duty officer", "Terminal operator"],
           "serious": ["Harbour master duty officer", "Terminal operator", "Capitanía Marítima de Barcelona (maritime authority)", "Port police"],
           "major": ["Harbour master duty officer", "Terminal operator", "Capitanía Marítima de Barcelona (maritime authority)", "Port police", "Port director and crisis room", "112 emergency services"]}
_ACTIONS = {
    "fire": ["Raise the alarm and muster the crew", "Call 112 and the Barcelona fire brigade (Bombers)", "Stop cargo work and bunkering at the berth", "Keep the quay road clear for the fire brigade"],
    "medical": ["Call 112 for an ambulance to the quay", "Give the ship priority berthing", "Keep VHF 12 open with the master", "Meet the ambulance at the terminal gate"],
    "pollution": ["Stop the transfer or the source", "Deploy the absorbent boom around the ship", "Inform SASEMAR (Salvamento Marítimo) and the port environmental team", "Photograph and sample the sheen for the report"],
    "collision": ["Check for injuries and hull damage", "Hold traffic in the channel", "Notify the ship's class society and P&I club", "Keep the voyage data recorder (VDR) data"],
    "security": ["Inform the port police and the terminal's security officer (ISPS)", "Hold the gate", "Keep CCTV footage", "Check the ISPS security level"],
    "mooring": ["Stop work at the berth if lines are at risk", "Send the mooring gang", "Add lines or a tug alongside if the wind keeps up"],
    "equipment": ["Stop the equipment and lock it out", "Call terminal maintenance", "Tell Nova and Helm if the ship's stay or crews change"],
}


def _incident_kind(category: str, text: str) -> str:
    s = f"{category} {text}".lower()
    for k, words in (("fire", ("fire", "smoke", "burn")), ("medical", ("medical", "injur", "heart", "ill", "casualt")), ("pollution", ("oil", "sheen", "spill", "pollut", "leak")),
                     ("collision", ("collision", "contact", "allision", "ground")), ("security", ("security", "unauthor", "intrud", "stowaway")),
                     ("mooring", ("mooring", "line parted", "rope")), ("equipment", ("crane", "equipment", "fault", "breakdown"))):
        if any(w in s for w in words):
            return k
    return "equipment"


def t_open_incident(ds, a: dict, now: datetime) -> dict:
    sev = str(a.get("severity") or "minor").lower()
    if sev not in _NOTIFY:
        raise ToolError("severity must be minor, serious or major.")
    category, text = str(a["category"]).strip(), str(a["description"]).strip()
    ship = find_ship(a["ship"]).name if a.get("ship") else None
    kind = _incident_kind(category, text)
    notify = list(_NOTIFY[sev])
    if kind == "pollution":
        notify.append("SASEMAR (Salvamento Marítimo) and the port environmental team")
    if kind in ("fire", "medical") and "112 emergency services" not in notify:
        notify.append("112 emergency services")
    with STATE.lock:
        ref = STATE.ref("INC", now, 900)
        rec = {"reference": ref, "reported_at": now, "category": category.capitalize(), "severity": sev, "ship": ship, "location": a.get("location") or "",
               "description": text, "status": "Reported", "owner": "Harbour master duty officer"}
        STATE.incidents.append(rec)
    if ds is not None and getattr(ds, "t", None) is not None:  # also on the studio's incident register
        row = {"id": None, "reference": ref, "vessel_name": ship or "", "port_name": "Barcelona", "category": category.lower(), "severity": sev,
               "description": text, "status": "logged", "reported_at": now}
        with ds._lock:
            ds.t["incidents"].append(row)
        if ds.sink:
            ds.sink(row)
    return {"reference": ref, "status": "Reported", "severity": sev, "ship": ship, "location": rec["location"], "notify": notify,
            "immediate_actions": _ACTIONS[kind], "opened_at": lt(now)}


def t_incident_board(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    with STATE.lock:
        mine = [dict(x) for x in STATE.incidents]
    rows = mine + pic.incidents
    want = str(a.get("status") or "open").lower()
    if want == "open":
        rows = [r for r in rows if r["status"] != "Closed"]
    rows.sort(key=lambda r: r["reported_at"], reverse=True)
    return {"time": lt(now), "incidents": [{**r, "reported_at": lt(r["reported_at"])} for r in rows[:15]], "count": len(rows)}


def t_emergency_berth(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    pic, plan = picture(now), plan_at(now)
    v = pic.visit_of(s)
    ready = max(now, v.arrived if v and v.arrived < now + 2 * H else now) + 45 * MIN
    opts = []
    for b in BERTHS:
        physical = [w for w in fits(s, b) if "takes" not in w]
        if physical:
            continue
        occupant = next((w for w in plan.visits if w.berth is b and w.berth_at <= ready < w.leaves_at + TURNAROUND and w is not v), None)
        if occupant and occupant.leaves_at + TURNAROUND > ready + 2 * H:
            continue
        start = max(ready, occupant.leaves_at + 30 * MIN) if occupant else ready
        moved = [w for w in plan.visits if w.berth is b and w is not v and start - TURNAROUND < w.berth_at < start + 4 * H and w is not occupant]
        opts.append({"berth": b.code, "terminal": b.terminal, "berthing": lt(start), "in": _dur(start - now),
                     "other_ships": [{"ship": w.ship.name, "waits": _dur(start + 4 * H + TURNAROUND - w.berth_at), "at_anchorage": phase_of(w, now) == "At anchorage"} for w in moved] or "none affected",
                     "_rank": (_mins(start - now) + 30 * len(moved)), "_start": start})
    opts.sort(key=lambda o: o["_rank"])
    crews = _crews_free(plan, s, ready, v)
    best = opts[0] if opts else None
    return {"ship": s.name, "reason": a.get("reason") or "emergency", "ready_to_berth_from": lt(ready), "options": [{k: o[k] for k in o if not k.startswith("_")} for o in opts[:3]],
            "fastest_crew": {"pilot": crews["pilot"], "tugs": crews["tugs"], "priority": "taken from the next routine job if needed"},
            "emergency_services": ["Ambulance (112 / SEM) to the quay at the berth", "Port police escort from the terminal gate", "Fire brigade on standby if the case needs it"],
            "proposal": f"Beacon proposes {best['berth']} at {hm(best['_start'])}" if best else "No berth can take the ship within two hours: keep it at anchor and send help by boat",
            "status": "Waiting for the Port Authority (emergencies are approved first)"}


# --------------------------------------------------------------------------- tools: Tide, the services desk
def _service_name(v: Any) -> str:
    s = str(v or "").lower()
    for name, words in (("fresh water", ("water", "agua")), ("bunkers", ("bunker", "fuel", "vlsfo", "mgo")), ("waste removal", ("waste", "garbage", "sludge", "marpol", "residu")),
                        ("provisions", ("provision", "stores", "food", "supply")), ("mooring", ("mooring", "lines"))):
        if any(w in s for w in words):
            return name
    raise ToolError(f"Unknown service '{v}'. Services: fresh water, bunkers, waste removal, provisions, mooring.")


def t_service_requests(ds, a: dict, now: datetime) -> dict:
    pic = picture(now)
    rows = [dict(r) for r in pic.services]
    with STATE.lock:
        rows += [dict(r) for r in STATE.bookings]
    if a.get("ship"):
        s = find_ship(a["ship"])
        rows = [r for r in rows if r["ship"] == s.name]
    if a.get("status"):
        want = str(a["status"]).lower()
        rows = [r for r in rows if want in r["status"].lower() or (want == "open" and r["status"] != "Completed")]
    rows.sort(key=lambda r: r["requested_at"], reverse=True)
    return {"time": lt(now), "requests": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows[:20]], "count": len(rows)}


def _service_window(s: Ship, v: Visit, service: str, qty: float, now: datetime, wanted: datetime | None, pic: Picture) -> dict:
    provider, notice_h, rate, unit = SERVICE_PROVIDERS[service]
    hours = service_hours(service, qty)
    latest_end = v.leaves_at - 45 * MIN
    start = service_start(v, service, now, wanted)
    if service == "bunkers":  # one barge: after its other deliveries
        busy = [(r["_start"], r["_end"]) for r in pic.services if r["service"] == "bunkers" and r.get("window")]
        with STATE.lock:
            busy += [(r["_start"], r["_end"]) for r in STATE.bookings if r["service"] == "bunkers"]
        for b0, b1 in sorted(busy):
            if b1 + 30 * MIN > start and b0 < start + timedelta(hours=hours):
                start = _ceil_q(b1 + 30 * MIN)
    end = start + timedelta(hours=hours)
    issues = []
    if end > latest_end:
        issues.append(f"would finish at {hm(end)}, after the ship must be ready to sail ({hm(latest_end)})")
    if service == "bunkers" and s.type == CRUISE:
        issues.append("bunkering a cruise ship alongside needs a simultaneous-operations plan (passengers aboard): the Port Authority decides")
    if service == "bunkers" and v.berth.code == "LIQUID-T3-B2":
        issues.append("no barge bunkering alongside the liquid terminal during cargo transfer")
    return {"provider": provider, "start": start, "end": end, "hours": hours, "issues": issues, "notice_hours": notice_h}


def t_service_availability(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    service = _service_name(a["service"])
    pic = picture(now)
    v = pic.visit_of(s)
    if v is None or phase_of(v, now) == "Departed":
        raise ToolError(f"{s.name} is not in port or expected in the next 36 hours.")
    qty = float(a.get("quantity") or {"fresh water": 120, "bunkers": 600, "waste removal": 10, "provisions": 3, "mooring": 4}[service])
    w = _service_window(s, v, service, qty, now, parse_time(a.get("from_time"), now), pic)
    price = None
    if service == "bunkers":
        bp = _bunker_price(now)
        price = {"fuel": f"VLSFO about {bp['VLSFO_usd_per_t']:,.0f} USD/t, {qty:,.0f} t = about {bp['VLSFO_usd_per_t'] * qty:,.0f} USD", "delivery": f"{bp['barge_delivery_eur']:,.0f} EUR barge delivery"}
    elif service in PRICES:
        per, base, mode, how = PRICES[service]
        price = {"estimate_eur": round(max(per * qty, base) if mode == "minimum" else per * qty + base, 2), "basis": how}
    return {"ship": s.name, "berth": v.berth.code, "alongside": f"{lt(v.berth_at)} to {lt(v.leaves_at)}", "service": service, "quantity": qty,
            "provider": w["provider"], "earliest_window": f"{lt(w['start'])} to {hm(w['end'])}", "notice_needed": f"{w['notice_hours']} h",
            "can_book": not w["issues"], "issues": w["issues"], "price": price,
            "conditions": {"bunkers": "Bunker checklist signed by ship and barge; no hot work and no cargo of dangerous goods alongside during the transfer.",
                           "fresh water": "Ship's crew connects the hose to the hydrant; potable water certificate on request.",
                           "waste removal": "MARPOL waste delivery receipt issued for the ship's records.",
                           "provisions": "Supplier's van and driver registered with terminal security (ISPS) before entry.", "mooring": "Booked with the berthing or unberthing."}[service]}


def t_book_service(ds, a: dict, now: datetime) -> dict:
    s = find_ship(a["ship"])
    service = _service_name(a["service"])
    pic = picture(now)
    v = pic.visit_of(s)
    if v is None or phase_of(v, now) == "Departed":
        raise ToolError(f"{s.name} is not in port or expected in the next 36 hours.")
    qty = float(a.get("quantity") or 0) or {"fresh water": 120, "bunkers": 600, "waste removal": 10, "provisions": 3, "mooring": 4}[service]
    w = _service_window(s, v, service, qty, now, parse_time(a.get("window_start"), now), pic)
    unit = SERVICE_PROVIDERS[service][3]
    with STATE.lock:
        ref = STATE.ref("SR", now)
        decided = not w["issues"]
        rec = {"id": ref, "ship": s.name, "berth": v.berth.code, "service": service, "quantity": f"{qty:g} {unit}", "requested_at": lt(now),
               "window": f"{lt(w['start'])} to {hm(w['end'])}", "provider": w["provider"], "status": "Scheduled" if decided else "Requested",
               "decided_by": "Tide (checks passed, booked at once)" if decided else "Waiting for the Port Authority: " + "; ".join(w["issues"]),
               "_start": w["start"], "_end": w["end"]}
        STATE.bookings.append(rec)
        if not decided:
            STATE.proposals.append({"id": ref, "agent": "Tide", "case": "Service", "ship": s.name, "summary": f"{service} {qty:g} {unit}: {'; '.join(w['issues'])}",
                                    "created_at": lt(now), "status": "Waiting for the Port Authority"})
    return {k: v for k, v in rec.items() if not k.startswith("_")} | {"next": "Echo confirms to the agency in its language." if decided else "The Port Authority decides; Echo tells the agency."}


# --------------------------------------------------------------------------- tools: Gateway, gate and trucks
def _loads_now(now: datetime) -> list[dict]:
    plan = plan_at(now)
    rows = [dict(ld) for ld in plan.loads if ld["ready_at"] - 12 * H <= now <= ld.get("delivered_at", ld["ready_at"] + 48 * H) + 6 * H]
    with STATE.lock:
        for ld in rows:
            if ld["container"] in STATE.trucks:
                ld.update(STATE.trucks[ld["container"]])
    return rows


def t_gate_status(ds, a: dict, now: datetime) -> dict:
    hours = max(1, min(int(a.get("hours_ahead") or 4), 12))
    loads = _loads_now(now)
    slots = []
    t = _floor(now, SLOT)
    while t < now + timedelta(hours=hours):
        n = sum(1 for ld in loads if ld.get("slot") == t and _has_truck(ld, now))
        slots.append({"slot": f"{hm(t)}-{hm(t + SLOT)}", "booked": n, "free": max(0, TRUCKS_PER_SLOT - n)})
        t += SLOT
    states = [(ld, load_status(ld, now)[0]) for ld in loads]
    today0 = datetime.combine((now + _offset(now)).date(), datetime.min.time(), tzinfo=UTC) - _offset(now)
    done_today = [ld for ld in loads if ld.get("delivered_at") and today0 <= ld["delivered_at"] <= now]
    return {"gate": "BEST Container Terminal gate", "time": lt(now), "capacity": f"{TRUCKS_PER_SLOT} trucks per 30-minute slot",
            "at_the_gate_now": [ld["truck"] for ld, st in states if st == "At the gate"], "loading_now": [ld["truck"] for ld, st in states if st == "Loading"],
            "ready_waiting_for_a_truck": sum(1 for _, st in states if st == "Ready, waiting for a truck"),
            "held_by_customs": sum(1 for _, st in states if st in ("Held by customs", "Waiting for a customs inspection")),
            "delivered_today": len(done_today), "average_turn_time_min": 25 if done_today else None, "slots": slots}


def t_container_pickups(ds, a: dict, now: datetime) -> dict:
    loads = _loads_now(now)
    if a.get("ship"):
        s = find_ship(a["ship"])
        loads = [ld for ld in loads if ld["ship"] == s.name]
    rows = []
    for ld in loads:
        st, steps = load_status(ld, now)
        released = _released(ld, now)
        rows.append({"container": ld["container"], "type": ld["description"], "weight_t": ld["weight_t"], "ship": ld["ship"], "ready": lt(ld["ready_at"]),
                     "customs": "Released" if released else ld["customs"],
                     "destination": ld["destination"], "company": ld["company"], "truck": ld.get("truck") if _has_truck(ld, now) else None,
                     "slot": lt(ld["slot"]) if _has_truck(ld, now) and ld.get("slot") else None,
                     "status": st, "gate_steps_done": steps})
    if a.get("status"):
        want = str(a["status"]).lower().strip()
        key = {"ready": "ready, waiting for a truck", "waiting": "ready, waiting for a truck", "no truck": "ready, waiting for a truck", "unassigned": "ready, waiting for a truck",
               "held": "customs", "customs": "customs"}.get(want, want)
        rows = [r for r in rows if key in r["status"].lower() or (key == "customs" and r["customs"] != "Released")]
    limit = max(1, min(int(a.get("limit") or 15), 40))
    return {"time": lt(now), "containers": rows[:limit], "shown": min(limit, len(rows)), "total": len(rows)}


def t_assign_truck(ds, a: dict, now: datetime) -> dict:
    loads = _loads_now(now)
    k = _key(a["container"])
    ld = next((x for x in loads if _key(x["container"]) == k), None)
    if ld is None:
        raise ToolError(f"No container {a['container']} waiting at the BEST terminal. Use acq_container_pickups.")
    st, _ = load_status(ld, now)
    if st in ("Held by customs", "Waiting for a customs inspection"):
        raise ToolError(f"{ld['container']} is {st.lower()}: it cannot be booked on a truck until customs releases it.")
    if not st.startswith(("Ready", "Still aboard", "Truck")):
        raise ToolError(f"{ld['container']} is already on its way: {st}.")
    company = str(a.get("company") or "").strip()
    if company:
        company = next((c for c in TRUCK_COMPANIES if _key(company) in _key(c)), None) or ""
        if not company:
            raise ToolError(f"No truck company '{a['company']}'. Companies: {', '.join(TRUCK_COMPANIES)}.")
    company = company or ld["company"]
    busy = {x["truck"]: x for x in loads if x.get("truck") and x["container"] != ld["container"] and not load_status(x, now)[0].startswith("Delivered")}
    earliest = max(now, ld["ready_at"]) + 20 * MIN
    slot = _floor(earliest, SLOT) + SLOT
    for _ in range(24):
        if sum(1 for x in loads if x.get("slot") == slot) < TRUCKS_PER_SLOT:
            break
        slot += SLOT
    free = [p for p, _ in TRUCK_COMPANIES[company] if p not in busy]
    plate = free[0] if free else min((p for p, _ in TRUCK_COMPANIES[company]), key=lambda p: busy[p].get("delivered_at") or now)
    delivered = slot + 35 * MIN + timedelta(minutes=ld["drive_min"])
    with STATE.lock:
        STATE.trucks[ld["container"]] = {"truck": plate, "slot": slot, "delivered_at": delivered, "company": company, "taken_at": now}
    _, driver = _driver(plate)
    return {"container": ld["container"], "truck": plate, "driver": driver, "company": company, "gate_slot": f"{hm(slot)}-{hm(slot + SLOT)}",
            "destination": ld["destination"], "expected_delivery": lt(delivered), "status": "Truck booked", "steps_at_the_gate": list(GATE_STEPS)}


def t_truck_tracker(ds, a: dict, now: datetime) -> dict:
    loads = _loads_now(now)
    want = str(a.get("company") or "").strip()
    rows = []
    for company, trucks in TRUCK_COMPANIES.items():
        if want and _key(want) not in _key(company):
            continue
        for plate, driver in trucks:
            mine = sorted((ld for ld in loads if ld.get("truck") == plate and (_has_truck(ld, now) or ld["slot"] <= now)), key=lambda ld: ld["slot"])
            cur = next((ld for ld in mine if ld["slot"] - 40 * MIN <= now < ld["delivered_at"] + timedelta(minutes=ld["drive_min"])), None)
            if cur is None:
                nxt = next((ld for ld in mine if ld["slot"] - 40 * MIN > now), None)
                state = f"At the yard, next load {nxt['container']} in the {hm(nxt['slot'])} slot" if nxt else "At the yard, free"
            else:
                st, _ = load_status(cur, now)
                if now < cur["slot"] - 15 * MIN:
                    st = f"Driving to the BEST gate for the {hm(cur['slot'])} slot"
                elif now >= cur["delivered_at"]:
                    st = f"Returning from {cur['destination']}"
                state = f"{st} ({cur['container']})"
            delivered = sum(1 for ld in mine if ld["delivered_at"] <= now and now - ld["delivered_at"] < 24 * H)
            rows.append({"truck": plate, "driver": driver, "company": company, "now": state, "delivered_last_24h": delivered})
    return {"time": lt(now), "trucks": rows}


# --------------------------------------------------------------------------- the catalog
def _p(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


_SHIP = {"type": "string", "description": "Ship name or IMO number, e.g. MSC BARCELONA"}
PORT, NOVA, HELM, ECHO, COMPASS, BEACON, TIDE, GATEWAY = ("AcquaMinds · Port", "AcquaMinds · Berth planning", "AcquaMinds · Crews", "AcquaMinds · Communications",
                                                         "AcquaMinds · Traffic", "AcquaMinds · Safety", "AcquaMinds · Services", "AcquaMinds · Gate and trucks")

TOOLS: dict[str, dict] = {
    "acq_port_overview": {"label": "Port overview", "category": PORT, "fn": t_port_overview,
                          "description": "The Port of Barcelona right now: berths in use, free and closed; ships alongside, moving, at anchor and expected in 12 hours; tugs and pilots at work; decisions waiting for the Port Authority; weather against the limits.",
                          "parameters": _p({})},
    "acq_ship_status": {"label": "Ship status", "category": PORT, "fn": t_ship_status,
                        "description": "One ship's particulars, what it needs (berth size, tugs, pilot certificate, cranes), its call (status, berth, ETA, berthing and departure), its crew jobs and its last messages.",
                        "parameters": _p({"ship": _SHIP}, ["ship"])},
    "acq_port_weather": {"label": "Port weather", "category": PORT, "fn": t_port_weather,
                         "description": "Wind, gusts, swell and visibility at the port now and every 3 hours ahead, against the pilotage limits and the berthing limit for ships of 300 m and more.",
                         "parameters": _p({"hours_ahead": {"type": "integer", "description": "Hours ahead, 0 to 48 (default 12)"}})},
    "acq_berth_schedule": {"label": "Berth schedule", "category": NOVA, "fn": t_berth_schedule,
                           "description": "The berth plan: for each berth, who is alongside now and every booking in the next hours (berthing, leaving, approved, proposed or forecast), and any closure.",
                           "parameters": _p({"hours_ahead": {"type": "integer", "description": "Window in hours, 4 to 48 (default 24)"}, "berth": {"type": "string", "description": "Optional berth code, e.g. BEST-T2-B1"}})},
    "acq_berth_options": {"label": "Berth options", "category": NOVA, "fn": t_berth_options,
                          "description": "Every checked option for one ship: each berth that fits (type, length, depth with 1 m under the keel), the earliest time it is free for the whole stay, the waiting, the tugs and pilot free then, ranked; and why the other berths do not fit.",
                          "parameters": _p({"ship": _SHIP, "from_time": {"type": "string", "description": "Optional earliest berthing the ship asks for, port local time (YYYY-MM-DD HH:MM or HH:MM)"},
                                            "stay_hours": {"type": "number", "description": "Optional hours alongside (default: the call's planned stay)"}}, ["ship"])},
    "acq_propose_berth_plan": {"label": "Propose a berth plan", "category": NOVA, "fn": t_propose_berth_plan,
                               "description": "Put one checked option to the Port Authority as a proposal: berth, berthing and leaving times, pilot and tugs. Refuses anything that is not a checked option. Books nothing until a person approves (auto-approve is off).",
                               "parameters": _p({"ship": _SHIP, "berth": {"type": "string", "description": "Berth code from acq_berth_options"},
                                                 "berthing_time": {"type": "string", "description": "Optional berthing time from the option, port local time"},
                                                 "stay_hours": {"type": "number", "description": "Optional hours alongside, the same as used in acq_berth_options (default: the call's planned stay)"},
                                                 "reason": {"type": "string", "description": "Why this option, in one sentence, for the Port Authority"}}, ["ship", "berth"])},
    "acq_stay_change_impact": {"label": "Stay change impact", "category": NOVA, "fn": t_stay_change_impact,
                               "description": "What happens if a ship stays longer, finishes early or wants to berth later: the new times, who else is affected (the next ship at the berth), the ways out (wait, move to another berth) and the one that disturbs nobody.",
                               "parameters": _p({"ship": _SHIP, "change": {"type": "string", "enum": ["extend_stay", "finish_early", "arrive_later"]},
                                                 "minutes": {"type": "integer", "description": "How much, in minutes"}, "hours": {"type": "number", "description": "Or how much, in hours"}}, ["ship", "change"])},
    "acq_open_proposals": {"label": "Open proposals", "category": NOVA, "fn": t_open_proposals,
                           "description": "Every decision waiting for the Port Authority, with the agent that proposes it (Nova, Helm, Compass, Beacon, Tide), the case and the ship.",
                           "parameters": _p({"agent": {"type": "string", "description": "Optional: only this agent's proposals (Nova, Helm, Compass, Beacon or Tide)"}})},
    "acq_crew_board": {"label": "Crew board", "category": HELM, "fn": t_crew_board,
                       "description": "What every tug, pilot and crane is doing now and its next job: tugs with company and bollard pull, pilots with certificates and shift, cranes by terminal; who is free and who is out of service.",
                       "parameters": _p({"kind": {"type": "string", "enum": ["all", "tugs", "pilots", "cranes"], "description": "Default all"}})},
    "acq_ship_crew_jobs": {"label": "Ship crew jobs", "category": HELM, "fn": t_ship_crew_jobs,
                           "description": "The crew jobs booked for one ship's arrival and departure: tugs (names, pull against what is needed), pilot (name, certificate), cranes, and how far each job is (assigned, seen, on the way, in progress, done).",
                           "parameters": _p({"ship": _SHIP}, ["ship"])},
    "acq_crew_replacements": {"label": "Crew replacements", "category": HELM, "fn": t_crew_replacements,
                              "description": "Who can take a job a crew cannot do: free tugs (contract company first, enough pull) or certified pilots (on duty first), ranked; puts the best one to the Port Authority as a proposal.",
                              "parameters": _p({"ship": _SHIP, "part": {"type": "string", "enum": ["arrival", "departure"]}, "crew": {"type": "string", "description": "Optional tug or pilot to replace, e.g. Mestral"},
                                                "reason": {"type": "string", "description": "Why the crew cannot do it"}}, ["ship"])},
    "acq_crew_change_requests": {"label": "Crew change requests", "category": HELM, "fn": t_crew_change_requests,
                                 "description": "Crews held up by a late ship and the jobs they would miss, with who Helm suggests instead and whether it is still open.",
                                 "parameters": _p({})},
    "acq_message_inbox": {"label": "Message inbox", "category": ECHO, "fn": t_message_inbox,
                          "description": "The port's messages from ships and agencies (VHF, WhatsApp, email), newest first: the original text and language, what was understood, which agent handles it and whether it was answered.",
                          "parameters": _p({"channel": {"type": "string", "description": "Optional: VHF, WhatsApp or Email"}, "ship": {"type": "string", "description": "Optional ship"},
                                            "limit": {"type": "integer", "description": "Messages to show, 1 to 30 (default 12)"}})},
    "acq_vhf_transcript": {"label": "VHF transcript", "category": ECHO, "fn": t_vhf_transcript,
                           "description": "The transcript of a recorded VHF call, by message id: who said what and when, the language, the confidence, and port control's answer on the same call.",
                           "parameters": _p({"message_id": {"type": "string", "description": "A VHF message id from the inbox, e.g. VHF-3A2F"}}, ["message_id"])},
    "acq_ship_conversation": {"label": "Ship conversation", "category": ECHO, "fn": t_ship_conversation,
                              "description": "The whole conversation with one ship and its agency on every channel, with port control's answers, in order.",
                              "parameters": _p({"ship": _SHIP}, ["ship"])},
    "acq_send_reply": {"label": "Send a reply", "category": ECHO, "fn": t_send_reply,
                       "description": "Write to a ship or its agency on its channel and in its language. Routine acknowledgements can be sent at once; anything that commits the port is kept as a draft for port control.",
                       "parameters": _p({"ship": _SHIP, "text": {"type": "string", "description": "The message, in the ship's language"}, "channel": {"type": "string", "description": "VHF 12, WhatsApp or Email (default: as the ship wrote)"},
                                         "language": {"type": "string", "description": "Language of the text"}, "send_now": {"type": "boolean", "description": "true only for a routine acknowledgement"}}, ["ship", "text"])},
    "acq_traffic_picture": {"label": "Traffic picture", "category": COMPASS, "fn": t_traffic_picture,
                            "description": "Every ship on AIS around the port: in the approaches, at anchor, moving in the harbour, alongside and outbound, with position, speed, course, distance to the entrance and ETA.",
                            "parameters": _p({"area": {"type": "string", "enum": ["all", "approaches", "anchorage", "harbour", "alongside", "outbound"]}})},
    "acq_eta_check": {"label": "ETA check", "category": COMPASS, "fn": t_eta_check,
                      "description": "A ship's declared ETA against its AIS track: the predicted arrival, the deviation, whether its berth slot still holds, and the new ETA to propose if not.",
                      "parameters": _p({"ship": _SHIP}, ["ship"])},
    "acq_departure_clearance": {"label": "Departure clearance", "category": COMPASS, "fn": t_departure_clearance,
                                "description": "Whether a ship alongside is clear to sail: cargo work, pilot, tugs, departure papers, the channel and the weather, each checked, with the time it can go or what holds it.",
                                "parameters": _p({"ship": _SHIP}, ["ship"])},
    "acq_channel_movements": {"label": "Channel movements", "category": COMPASS, "fn": t_channel_movements,
                              "description": "Every movement through the north and south entrances in the next hours, and the clashes where two big ships would meet in the inner main channel, with the order to take.",
                              "parameters": _p({"hours_ahead": {"type": "integer", "description": "1 to 24 (default 6)"}})},
    "acq_open_incident": {"label": "Open an incident", "category": BEACON, "fn": t_open_incident,
                          "description": "Open an incident (category, severity minor, serious or major, what happened, ship, location): returns its reference, who must be told and the immediate actions for that kind of incident.",
                          "parameters": _p({"category": {"type": "string", "description": "e.g. medical, fire, pollution, collision, mooring, security, equipment"}, "severity": {"type": "string", "enum": ["minor", "serious", "major"]},
                                            "description": {"type": "string", "description": "What happened, factually"}, "ship": {"type": "string", "description": "Optional ship"}, "location": {"type": "string", "description": "Optional berth or position"}},
                                           ["category", "severity", "description"])},
    "acq_incident_board": {"label": "Incident board", "category": BEACON, "fn": t_incident_board,
                           "description": "Incidents at the port with their reference, category, severity, ship, place, owner and status.",
                           "parameters": _p({"status": {"type": "string", "enum": ["open", "all"], "description": "Default open"}})},
    "acq_emergency_berth": {"label": "Emergency berth", "category": BEACON, "fn": t_emergency_berth,
                            "description": "The first berth that can take a ship in trouble (it must fit physically; any terminal), when, which ships would wait and how long, the fastest pilot and tugs, and the emergency services to send.",
                            "parameters": _p({"ship": _SHIP, "reason": {"type": "string", "description": "What the emergency is"}}, ["ship"])},
    "acq_service_requests": {"label": "Service requests", "category": TIDE, "fn": t_service_requests,
                             "description": "Requests for fresh water, bunkers, waste removal, provisions and mooring: ship, quantity, window, provider, status and who decided.",
                             "parameters": _p({"ship": {"type": "string", "description": "Optional ship"}, "status": {"type": "string", "description": "Optional: open, requested, scheduled, in progress, completed"}})},
    "acq_service_availability": {"label": "Service availability", "category": TIDE, "fn": t_service_availability,
                                 "description": "When a service can be delivered to a ship during its stay: provider, earliest window after the notice time, anything that stops it, the price estimate and the conditions.",
                                 "parameters": _p({"ship": _SHIP, "service": {"type": "string", "description": "fresh water, bunkers, waste removal, provisions or mooring"},
                                                   "quantity": {"type": "number", "description": "m³ of water or waste, tonnes of fuel, pallets"}, "from_time": {"type": "string", "description": "Optional earliest start, port local time"}}, ["ship", "service"])},
    "acq_book_service": {"label": "Book a service", "category": TIDE, "fn": t_book_service,
                         "description": "Book a service for a ship. If every check passes Tide books it at once; if something needs a decision (a cruise ship's bunkering, not enough time) it goes to the Port Authority.",
                         "parameters": _p({"ship": _SHIP, "service": {"type": "string", "description": "fresh water, bunkers, waste removal, provisions or mooring"},
                                           "quantity": {"type": "number"}, "window_start": {"type": "string", "description": "Optional start, port local time"}}, ["ship", "service"])},
    "acq_gate_status": {"label": "Gate status", "category": GATEWAY, "fn": t_gate_status,
                        "description": "The BEST terminal gate now: trucks at the gate and loading, containers ready without a truck, held by customs, delivered today, and the 30-minute slots ahead with how many are free.",
                        "parameters": _p({"hours_ahead": {"type": "integer", "description": "1 to 12 (default 4)"}})},
    "acq_container_pickups": {"label": "Container pickups", "category": GATEWAY, "fn": t_container_pickups,
                              "description": "Import containers leaving by road: number, type, weight, ship, when ready, customs, destination, truck company, truck, slot and status (aboard, held, waiting, booked, at the gate, loading, on the road, delivered).",
                              "parameters": _p({"ship": {"type": "string", "description": "Optional ship"}, "status": {"type": "string", "description": "Optional: ready (released, no truck yet), held (customs), booked, at the gate, loading, on the road, delivered"},
                                                "limit": {"type": "integer", "description": "1 to 40 (default 15)"}})},
    "acq_assign_truck": {"label": "Assign a truck", "category": GATEWAY, "fn": t_assign_truck,
                         "description": "Book a truck and a gate slot for a container released by customs: the company's next free truck, the first slot with room, the driver and the expected delivery.",
                         "parameters": _p({"container": {"type": "string", "description": "Container number, e.g. MSCU1234565"}, "company": {"type": "string", "description": "Optional: Llobregat Haulage or Vallès Trucking"}}, ["container"])},
    "acq_truck_tracker": {"label": "Truck tracker", "category": GATEWAY, "fn": t_truck_tracker,
                          "description": "Where each truck is: at the yard, driving to the gate, at the gate, loading, on the road (km to go) or returning, and its loads delivered in the last 24 hours.",
                          "parameters": _p({"company": {"type": "string", "description": "Optional: Llobregat Haulage or Vallès Trucking"}})},
}

mc.BUILTIN_TOOLS.update(TOOLS)
