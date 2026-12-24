"""Maritime reference dataset and the built-in maritime tools.

Standard library only. The studio loads a `Dataset` from PostgreSQL; every exported agent
loads the same dataset from a JSON snapshot, so tools behave identically in both places.
Replace the Dataset with your own port-community, AIS or ERP integrations to go live.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from typing import Any, Callable

from . import sea_routes as sr

UTC = timezone.utc

DT_FIELDS: dict[str, tuple[str, ...]] = {
    "voyages": ("departed_at", "eta"),
    "berth_bookings": ("etb", "etd"),
    "port_resources": ("busy_until",),
    "bunker_prices": ("as_of",),
    "incidents": ("reported_at",),
}
TABLES = (
    "ports", "berths", "vessels", "voyages", "berth_bookings", "port_resources",
    "psc_inspections", "vessel_certificates", "port_tariffs", "bunker_prices", "incidents",
)
CO2_FACTOR = {"HFO": 3.114, "VLSFO": 3.151, "LFO": 3.151, "MGO": 3.206, "MDO": 3.206, "LNG": 2.750, "METHANOL": 1.375}


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_dt(v: Any) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    s = str(v).replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M"):
        try:
            d = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date/time '{v}'. Use ISO 8601, e.g. 2026-03-14 06:30.")


def iso(d: datetime | None) -> str | None:
    return d.astimezone(UTC).strftime("%Y-%m-%d %H:%M") if d else None


def _norm(s: str) -> str:
    s = re.sub(r"^(m/?v|m/?t|s/?s|mv|mt|ss)\s+", "", s.strip().lower())
    return re.sub(r"[^a-z0-9]+", "", s)


def _jitter(seed: int, scale: float, salt: int = 0) -> float:
    x = math.sin(seed * 12.9898 + salt * 78.233) * 43758.5453
    return ((x - math.floor(x)) - 0.5) * 2 * scale


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# --------------------------------------------------------------------------- weather
def _noise(seed: float, t_h: float) -> list[float]:
    return [math.sin(2 * math.pi * t_h / p + seed * (i + 1) * 2.399) for i, p in enumerate((17.3, 41.7, 93.1))]


def weather_at(port: dict, when: datetime) -> dict:
    t_h = when.timestamp() / 3600
    seed = (port["id"] * 0.7391) % 6.2832
    n1, n2, n3 = _noise(seed, t_h)
    peak = 15 if port["lat"] >= 0 else 197
    seasonal = 1 + port["season_amp"] * math.cos(2 * math.pi * (when.timetuple().tm_yday - peak) / 365)
    wind = max(1.0, port["climate_wind_kn"] * seasonal * (1 + 0.55 * (0.6 * n1 + 0.4 * n2)))
    gust = wind * (1.22 + 0.12 * (n2 + 1) / 2)
    wave = max(0.1, port["climate_wave_m"] * seasonal * (1 + 0.45 * n1 + 0.2 * n2))
    vis = _clamp(9.5 - 7.5 * max(0.0, n3) ** 1.6 - 1.2 * max(0.0, n2), 0.4, 10.0)
    tide = port["tide_range_m"] * 0.5 * (1 + math.sin(2 * math.pi * t_h / 12.42 + seed))
    warnings = []
    if wind >= port["limit_wind_kn"]:
        warnings.append(f"Wind {round(wind)} kn exceeds the {round(port['limit_wind_kn'])} kn pilotage limit")
    if wave >= port["limit_wave_m"]:
        warnings.append(f"Swell {wave:.1f} m exceeds the {port['limit_wave_m']:.1f} m pilotage limit")
    if vis < 1.0:
        warnings.append("Restricted visibility (below 1 nm)")
    if wind >= 34:
        warnings.append("Gale warning in force")
    return {
        "time_utc": iso(when), "wind_kn": round(wind), "gust_kn": round(gust), "wind_dir_deg": int((seed * 57.3 + 90 * n2 + 180) % 360),
        "wave_height_m": round(wave, 1), "visibility_nm": round(vis, 1), "tide_height_m": round(tide, 1),
        "pilotage_ok": wind < port["limit_wind_kn"] and wave < port["limit_wave_m"] and vis >= 0.5, "warnings": warnings,
    }


# --------------------------------------------------------------------------- consumption model
_DESIGN = {  # type: (consumption t/day, reference dwt, design speed kn)
    "container": (110.0, 100000, 22.0), "bulk": (32.0, 80000, 14.0), "tanker": (38.0, 110000, 14.5),
    "general": (17.0, 15000, 13.0), "ro-ro": (60.0, 20000, 19.0),
}


def design_profile(vtype: str, dwt: float) -> tuple[float, float]:
    """(main-engine t/day at design speed, design speed kn) for a ship type and size."""
    base, ref, spd = _DESIGN.get(vtype, _DESIGN["general"])
    return round(base * (max(dwt, 1000) / ref) ** 0.7, 1), spd


def fuel_per_day(design_t_day: float, design_kn: float, speed_kn: float) -> float:
    return design_t_day * (max(speed_kn, 0.1) / design_kn) ** 3  # cubic speed law


def aux_per_day(gt: float, vtype: str) -> float:
    return round(2.0 + gt / (22000 if vtype == "container" else 35000), 1)


# --------------------------------------------------------------------------- CII (IMO MEPC.353/354)
_CII_REF = {  # type: (a, c) so that CII_ref = a * capacity^-c  [gCO2 / (dwt.nm)]
    "bulk": (4745.0, 0.622), "tanker": (5247.0, 0.610), "container": (1984.0, 0.489), "general": (31948.0, 0.792), "ro-ro": (5247.0, 0.610),
}
_CII_Z = {2023: 5, 2024: 7, 2025: 9, 2026: 11}


def cii_rating(co2_t: float, dwt: float, distance_nm: float, vtype: str, year: int = 2026) -> dict:
    a, c = _CII_REF.get(vtype, _CII_REF["tanker"])
    if vtype == "general" and dwt < 20000:
        a, c = 588.0, 0.3885
    ref = a * dwt ** (-c)
    z = _CII_Z.get(min(max(year, 2023), 2026), 11)
    required = ref * (1 - z / 100)
    attained = co2_t * 1e6 / (dwt * distance_nm) if dwt and distance_nm else 0.0
    r = attained / required if required else 0
    band = "A" if r <= 0.86 else "B" if r <= 0.94 else "C" if r <= 1.06 else "D" if r <= 1.18 else "E"
    return {"attained_cii": round(attained, 2), "required_cii": round(required, 2), "reduction_factor_pct": z, "rating": band, "ratio": round(r, 2)}


# --------------------------------------------------------------------------- dataset
class Dataset:
    def __init__(self, tables: dict[str, list[dict]], generated_at: Any = None, incident_sink: Callable[[dict], None] | None = None):
        self.t: dict[str, list[dict]] = {n: [dict(r) for r in tables.get(n, [])] for n in TABLES}
        for name, fields in DT_FIELDS.items():
            for r in self.t[name]:
                for f in fields:
                    r[f] = parse_dt(r.get(f))
        self.generated_at = parse_dt(generated_at) or utcnow()
        self.sink = incident_sink
        self._lock = Lock()
        self._index()

    # -- loading
    @classmethod
    def from_json(cls, data: dict | str, rebase: bool = True, **kw) -> "Dataset":
        if isinstance(data, str):
            with open(data, encoding="utf-8") as f:
                data = json.load(f)
        ds = cls(data["tables"], data.get("generated_at"), **kw)
        if rebase:
            ds.shift(utcnow() - ds.generated_at)
        return ds

    def to_json(self) -> dict:
        out: dict[str, list[dict]] = {}
        for n, rows in self.t.items():
            out[n] = []
            for r in rows:
                row = dict(r)
                for f in DT_FIELDS.get(n, ()):
                    row[f] = iso(row.get(f)) if row.get(f) else None
                out[n].append(row)
        return {"generated_at": self.generated_at.isoformat(), "tables": out}

    def shift(self, delta: timedelta) -> None:
        for name, fields in DT_FIELDS.items():
            for r in self.t[name]:
                for f in fields:
                    if r.get(f):
                        r[f] = r[f] + delta
        self.generated_at = self.generated_at + delta

    def _index(self) -> None:
        t = self.t
        self.ports = {p["id"]: p for p in t["ports"]}
        self.port_keys: dict[str, dict] = {}
        for p in t["ports"]:
            for k in (p["name"], p["unlocode"], p["name"].replace(" ", "")):
                self.port_keys[_norm(k)] = p
        self.vessels = {v["id"]: v for v in t["vessels"]}
        self.vessel_keys: dict[str, dict] = {}
        for v in t["vessels"]:
            for k in (v["imo"], v["mmsi"], v["name"]):
                self.vessel_keys[_norm(k)] = v
        self.berths = {b["id"]: b for b in t["berths"]}
        self.berths_by_port: dict[int, list[dict]] = {}
        for b in t["berths"]:
            self.berths_by_port.setdefault(b["port_id"], []).append(b)
        self.bookings_by_berth: dict[int, list[dict]] = {}
        self.booking_by_voyage: dict[int, dict] = {}
        for bk in t["berth_bookings"]:
            self.bookings_by_berth.setdefault(bk["berth_id"], []).append(bk)
            if bk.get("voyage_id"):
                self.booking_by_voyage[bk["voyage_id"]] = bk
        for lst in self.bookings_by_berth.values():
            lst.sort(key=lambda b: b["etb"])
        self.voyages_by_vessel: dict[int, list[dict]] = {}
        for v in t["voyages"]:
            self.voyages_by_vessel.setdefault(v["vessel_id"], []).append(v)
        for lst in self.voyages_by_vessel.values():
            lst.sort(key=lambda v: v["departed_at"])
        self.resources_by_port: dict[int, list[dict]] = {}
        for r in t["port_resources"]:
            self.resources_by_port.setdefault(r["port_id"], []).append(r)
        self.tariffs_by_port: dict[int, list[dict]] = {}
        for r in t["port_tariffs"]:
            self.tariffs_by_port.setdefault(r["port_id"], []).append(r)
        self.psc_by_vessel: dict[int, list[dict]] = {}
        for r in t["psc_inspections"]:
            self.psc_by_vessel.setdefault(r["vessel_id"], []).append(r)
        self.certs_by_vessel: dict[int, list[dict]] = {}
        for r in t["vessel_certificates"]:
            self.certs_by_vessel.setdefault(r["vessel_id"], []).append(r)

    # -- lookups
    def find_port(self, ref: Any) -> dict | None:
        if isinstance(ref, int):
            return self.ports.get(ref)
        return self.port_keys.get(_norm(str(ref))) if ref else None

    def find_vessel(self, ref: Any) -> dict | None:
        if isinstance(ref, int):
            return self.vessels.get(ref)
        return self.vessel_keys.get(_norm(str(ref))) if ref else None

    def port_names(self) -> str:
        return ", ".join(sorted(p["name"] for p in self.t["ports"]))

    def vessel_names(self, limit: int = 12) -> str:
        return ", ".join(v["name"] for v in self.t["vessels"][:limit]) + (", ..." if len(self.t["vessels"]) > limit else "")

    def current_voyage(self, vessel_id: int, now: datetime) -> dict | None:
        vs = self.voyages_by_vessel.get(vessel_id) or []
        cur = None
        for v in vs:
            if v["departed_at"] <= now:
                cur = v
        return cur or (vs[0] if vs else None)

    def hub(self, port: dict) -> str | None:
        return sr.HUBS.get(port["unlocode"])

    def route(self, origin: dict, dest: dict) -> list[tuple[float, float]]:
        return sr.route_between((origin["lat"], origin["lon"], self.hub(origin)), (dest["lat"], dest["lon"], self.hub(dest)))

    # -- vessel state
    def vessel_state(self, v: dict, now: datetime | None = None) -> dict:
        now = now or utcnow()
        voy = self.current_voyage(v["id"], now)
        base = {"imo": v["imo"], "name": v["name"], "type": v["type"], "flag": v["flag"], "loa_m": v["loa_m"], "draft_m": v["draft_m"], "dwt": v["dwt"]}
        if not voy:
            return {**base, "status": "idle", "lat": 0.0, "lon": 0.0, "heading": 0, "speed_kn": 0.0}
        o, d = self.ports[voy["origin_port_id"]], self.ports[voy["dest_port_id"]]
        base.update({"origin": o["name"], "origin_unlocode": o["unlocode"], "destination": d["name"], "destination_unlocode": d["unlocode"],
                     "eta": iso(voy["eta"]), "departed": iso(voy["departed_at"]), "cargo": voy["cargo"], "voyage_id": voy["id"]})
        route = self.route(o, d)
        total = sr.polyline_nm(route)
        if now < voy["eta"]:
            span = (voy["eta"] - voy["departed_at"]).total_seconds() or 1
            p = _clamp((now - voy["departed_at"]).total_seconds() / span, 0, 1)
            lat, lon, hdg = sr.point_along(route, p * total)
            return {**base, "status": "underway", "lat": round(lat, 4), "lon": round(lon, 4), "heading": round(hdg), "speed_kn": voy["speed_kn"],
                    "progress_pct": round(p * 100), "remaining_nm": round((1 - p) * total), "total_nm": round(total)}
        bk = self.booking_by_voyage.get(voy["id"])
        base.update({"progress_pct": 100, "remaining_nm": 0, "total_nm": round(total), "speed_kn": 0.0, "heading": 0})
        if bk and bk["etb"] <= now < bk["etd"]:
            berth = self.berths[bk["berth_id"]]
            return {**base, "status": "at_berth", "berth": berth["code"], "terminal": berth["terminal"], "etb": iso(bk["etb"]), "etd": iso(bk["etd"]),
                    "lat": round(d["lat"] + _jitter(berth["id"], 0.004, 1), 4), "lon": round(d["lon"] + _jitter(berth["id"], 0.004, 2), 4)}
        hub = sr.NODES.get(self.hub(d) or "", (d["lat"], d["lon"]))
        f = 0.05 + abs(_jitter(v["id"], 0.05, 3))
        lat = d["lat"] + (hub[0] - d["lat"]) * f + _jitter(v["id"], 0.03, 4)
        lon = d["lon"] + (hub[1] - d["lon"]) * f + _jitter(v["id"], 0.03, 5)
        extra = {"etb": iso(bk["etb"]), "etd": iso(bk["etd"]), "berth": self.berths[bk["berth_id"]]["code"]} if bk else {}
        return {**base, **extra, "status": "at_anchor", "lat": round(lat, 4), "lon": round(lon, 4)}

    def fleet(self, now: datetime | None = None) -> list[dict]:
        now = now or utcnow()
        return [self.vessel_state(v, now) for v in self.t["vessels"]]

    # -- berth planning helpers
    def _tugs_free(self, port_id: int, at: datetime) -> int:
        return sum(1 for r in self.resources_by_port.get(port_id, []) if r["kind"] == "tug" and (not r["busy_until"] or r["busy_until"] <= at))

    def _pilots_free(self, port_id: int, at: datetime) -> int:
        return sum(1 for r in self.resources_by_port.get(port_id, []) if r["kind"] == "pilot" and (not r["busy_until"] or r["busy_until"] <= at))

    def berth_windows(self, port: dict, loa: float, draft: float, kind: str | None, stay_h: float, start: datetime, horizon_h: float, limit: int = 4) -> list[dict]:
        end = start + timedelta(hours=horizon_h)
        turn = timedelta(hours=1.5)
        out = []
        for b in self.berths_by_port.get(port["id"], []):
            if b["length_m"] < loa + 15 or b["depth_m"] < draft + 1.0:
                continue
            if kind and b["kind"] != kind and not (b["kind"] == "general" and kind in ("general", "ro-ro")):
                continue
            cursor = start
            for bk in self.bookings_by_berth.get(b["id"], []):
                if bk["etd"] + turn <= cursor:
                    continue
                gap_end = bk["etb"] - turn
                if gap_end - cursor >= timedelta(hours=stay_h):
                    out.append((cursor, gap_end, b))
                    break
                cursor = max(cursor, bk["etd"] + turn)
                if cursor >= end:
                    break
            else:
                if cursor < end:
                    out.append((cursor, end + timedelta(days=30), b))
        out.sort(key=lambda x: x[0])
        res = []
        for s, e, b in out[:limit]:
            res.append({"berth": b["code"], "terminal": b["terminal"], "kind": b["kind"], "length_m": b["length_m"], "depth_m": b["depth_m"], "cranes": b["cranes"],
                        "free_from_utc": iso(s), "free_until_utc": iso(e) if e < end + timedelta(days=1) else "open-ended",
                        "wait_hours": round(max((s - start).total_seconds() / 3600, 0), 1), "tugs_available": self._tugs_free(port["id"], s), "pilot_available": self._pilots_free(port["id"], s) > 0})
        return res

    def berth_schedule(self, port: dict, now: datetime, hours: int = 72) -> list[dict]:
        end = now + timedelta(hours=hours)
        rows = []
        for b in sorted(self.berths_by_port.get(port["id"], []), key=lambda x: x["code"]):
            bks = [bk for bk in self.bookings_by_berth.get(b["id"], []) if bk["etd"] > now and bk["etb"] < end]
            rows.append({"berth": b["code"], "terminal": b["terminal"], "kind": b["kind"], "length_m": b["length_m"],
                         "bookings": [{"vessel": bk["vessel_name"], "etb": iso(bk["etb"]), "etd": iso(bk["etd"]), "status": bk["status"]} for bk in bks]})
        return rows

    def port_summary(self, now: datetime | None = None) -> list[dict]:
        now = now or utcnow()
        states = self.fleet(now)
        out = []
        for p in self.t["ports"]:
            berths = self.berths_by_port.get(p["id"], [])
            occupied = sum(1 for b in berths if any(bk["etb"] <= now < bk["etd"] for bk in self.bookings_by_berth.get(b["id"], [])))
            here = [s for s in states if s.get("destination_unlocode") == p["unlocode"]]
            out.append({"unlocode": p["unlocode"], "name": p["name"], "country": p["country"], "lat": p["lat"], "lon": p["lon"], "berths": len(berths), "occupied": occupied,
                        "at_anchor": sum(1 for s in here if s["status"] == "at_anchor"),
                        "arrivals_24h": sum(1 for s in here if s["status"] == "underway" and parse_dt(s["eta"]) <= now + timedelta(hours=24))})
        return out


# --------------------------------------------------------------------------- built-in tools
def _need_port(ds: Dataset, ref: Any) -> dict:
    p = ds.find_port(ref)
    if not p:
        raise ToolError(f"Port '{ref}' not found. Known ports: {ds.port_names()}.")
    return p


def _need_vessel(ds: Dataset, ref: Any) -> dict:
    v = ds.find_vessel(ref)
    if not v:
        raise ToolError(f"Vessel '{ref}' not found. Try an IMO number or one of: {ds.vessel_names()}.")
    return v


class ToolError(Exception):
    pass


def t_vessel_lookup(ds: Dataset, a: dict, now: datetime) -> dict:
    v = _need_vessel(ds, a["vessel"])
    st = ds.vessel_state(v, now)
    return {"imo": v["imo"], "mmsi": v["mmsi"], "name": v["name"], "type": v["type"], "flag": v["flag"], "built_year": v["built_year"], "age_years": now.year - v["built_year"],
            "loa_m": v["loa_m"], "beam_m": v["beam_m"], "draft_m": v["draft_m"], "gt": v["gt"], "dwt": v["dwt"], "owner": v["owner"], "manager": v["manager"],
            "class_society": v["class_society"], "design_speed_kn": v["design_speed_kn"],
            "position": {"lat": st["lat"], "lon": st["lon"], "heading": st["heading"], "speed_kn": st["speed_kn"]}, "status": st["status"],
            "voyage": {k: st[k] for k in ("origin", "destination", "departed", "eta", "cargo", "progress_pct", "remaining_nm", "berth", "etb", "etd") if k in st}}


def t_port_info(ds: Dataset, a: dict, now: datetime) -> dict:
    p = _need_port(ds, a["port"])
    berths = ds.berths_by_port.get(p["id"], [])
    kinds: dict[str, int] = {}
    for b in berths:
        kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
    res = ds.resources_by_port.get(p["id"], [])
    wx = weather_at(p, now)
    return {"port": p["name"], "unlocode": p["unlocode"], "country": p["country"], "position": {"lat": p["lat"], "lon": p["lon"]}, "timezone": p["timezone"],
            "max_draft_m": p["max_draft_m"], "max_loa_m": p["max_loa_m"], "pilotage_compulsory": p["pilotage_compulsory"], "vts_channel": p["vts_channel"],
            "working_hours": p["working_hours"], "tide_range_m": p["tide_range_m"], "berths": {"total": len(berths), "by_type": kinds},
            "tugs": sum(1 for r in res if r["kind"] == "tug"), "pilots": sum(1 for r in res if r["kind"] == "pilot"),
            "pilotage_limits": {"wind_kn": p["limit_wind_kn"], "wave_m": p["limit_wave_m"]}, "conditions_now": {k: wx[k] for k in ("wind_kn", "wave_height_m", "visibility_nm", "pilotage_ok")},
            "notes": p["notes"]}


def t_port_arrivals(ds: Dataset, a: dict, now: datetime) -> dict:
    p = _need_port(ds, a["port"])
    hours = int(a.get("hours_ahead", 48))
    vt = (a.get("vessel_type") or "").lower() or None
    rows = []
    for v in ds.t["vessels"]:
        st = ds.vessel_state(v, now)
        if st.get("destination_unlocode") != p["unlocode"] or st["status"] == "at_berth":
            continue
        if st["status"] == "underway" and parse_dt(st["eta"]) > now + timedelta(hours=hours):
            continue
        if vt and v["type"] != vt:
            continue
        rows.append({"vessel": v["name"], "imo": v["imo"], "type": v["type"], "loa_m": v["loa_m"], "draft_m": v["draft_m"], "status": st["status"], "eta_utc": st["eta"],
                     "remaining_nm": st.get("remaining_nm"), "berth": st.get("berth"), "etb_utc": st.get("etb"), "cargo": st["cargo"]})
    rows.sort(key=lambda r: r["eta_utc"])
    return {"port": p["name"], "window_hours": hours, "count": len(rows), "arrivals": rows}


def _remaining_route(ds: Dataset, st: dict, dest: dict) -> list[tuple[float, float]]:
    cur = (st["lat"], st["lon"])
    if st.get("destination_unlocode") == dest["unlocode"]:
        o = ds.find_port(st["origin_unlocode"])
        route = ds.route(o, dest)
        total = sr.polyline_nm(route)
        travelled = total - st["remaining_nm"]
        acc, rest = 0.0, [cur]
        for p, q in zip(route, route[1:]):
            seg = sr.gc_nm(*p, *q)
            if acc + seg > travelled:
                rest.append(q)
            acc += seg
        return rest if len(rest) > 1 else [cur, (dest["lat"], dest["lon"])]
    node = sr.nearest_node(*cur)
    return [cur] + sr.route_between((*sr.NODES[node], node), (dest["lat"], dest["lon"], ds.hub(dest)))


def t_predict_eta(ds: Dataset, a: dict, now: datetime) -> dict:
    v = _need_vessel(ds, a["vessel"])
    st = ds.vessel_state(v, now)
    if st["status"] != "underway":
        return {"vessel": v["name"], "status": st["status"], "destination": st.get("destination"), "message": f"{v['name']} is already {st['status'].replace('_', ' ')} at {st.get('destination')}.", "berth": st.get("berth"), "etb_utc": st.get("etb")}
    dest = _need_port(ds, a["port"]) if a.get("port") else ds.find_port(st["destination_unlocode"])
    speed = float(a.get("speed_kn") or st["speed_kn"])
    rest = _remaining_route(ds, st, dest)
    nm = sr.polyline_nm(rest)
    eta = now + timedelta(hours=nm / speed)
    wx = weather_at(dest, eta)
    delay = 0.0 if wx["pilotage_ok"] else 6.0
    plan = parse_dt(st["eta"]) if dest["unlocode"] == st["destination_unlocode"] else None
    return {"vessel": v["name"], "destination": dest["name"], "remaining_nm": round(nm), "speed_kn": speed, "planned_eta_utc": iso(plan) if plan else None,
            "predicted_eta_utc": iso(eta + timedelta(hours=delay)), "deviation_hours": round((eta + timedelta(hours=delay) - plan).total_seconds() / 3600, 1) if plan else None,
            "weather_at_arrival": {"wind_kn": wx["wind_kn"], "wave_height_m": wx["wave_height_m"], "pilotage_ok": wx["pilotage_ok"]},
            "weather_delay_hours": delay, "confidence": round(_clamp(0.93 - nm / 9000, 0.55, 0.93), 2)}


def t_berth_availability(ds: Dataset, a: dict, now: datetime) -> dict:
    p = _need_port(ds, a["port"])
    loa, draft = float(a["loa_m"]), float(a["draft_m"])
    if draft > p["max_draft_m"]:
        return {"port": p["name"], "feasible": False, "reason": f"Draft {draft} m exceeds the port limit of {p['max_draft_m']} m."}
    if loa > p["max_loa_m"]:
        return {"port": p["name"], "feasible": False, "reason": f"Length {loa} m exceeds the port limit of {p['max_loa_m']} m."}
    start = parse_dt(a.get("from_utc")) or now
    kind = (a.get("cargo_type") or "").lower() or None
    stay = float(a.get("stay_hours", 24))
    horizon = float(a.get("hours_ahead", 72))
    slots = ds.berth_windows(p, loa, draft, kind, stay, start, horizon)
    if not slots:
        slots = ds.berth_windows(p, loa, draft, kind, stay, start, 24 * 14, limit=2)
        return {"port": p["name"], "feasible": bool(slots), "window_hours": horizon, "slots": [],
                "message": f"No suitable berth is free within {int(horizon)} h." + (f" Earliest opening: berth {slots[0]['berth']} from {slots[0]['free_from_utc']} UTC." if slots else " No berth of the required size exists."),
                "earliest": slots[:1]}
    return {"port": p["name"], "feasible": True, "window_hours": horizon, "stay_hours": stay, "slots": slots}


def t_marine_weather(ds: Dataset, a: dict, now: datetime) -> dict:
    p = _need_port(ds, a["port"])
    hours = int(a.get("hours_ahead", 0))
    out = {"port": p["name"], "now": weather_at(p, now), "limits": {"wind_kn": p["limit_wind_kn"], "wave_m": p["limit_wave_m"]}}
    if hours > 0:
        out["forecast"] = [weather_at(p, now + timedelta(hours=h)) for h in range(3, min(hours, 72) + 1, 3)]
        ok = [f for f in out["forecast"] if f["pilotage_ok"]]
        out["next_pilotage_window_utc"] = ok[0]["time_utc"] if ok and not out["now"]["pilotage_ok"] else None
    return out


def t_jit_arrival_advice(ds: Dataset, a: dict, now: datetime) -> dict:
    v = _need_vessel(ds, a["vessel"])
    st = ds.vessel_state(v, now)
    if st["status"] != "underway":
        return {"vessel": v["name"], "action": "none", "message": f"{v['name']} is {st['status'].replace('_', ' ')}; speed advice only applies to vessels under way."}
    dest = ds.find_port(st["destination_unlocode"])
    ready = parse_dt(a.get("berth_ready_utc")) or (parse_dt(st["etb"]) if st.get("etb") else None)
    if not ready:
        slots = ds.berth_windows(dest, v["loa_m"], v["draft_m"], None, 24, parse_dt(st["eta"]), 96, limit=1)
        ready = parse_dt(slots[0]["free_from_utc"]) if slots else None
    if not ready:
        return {"vessel": v["name"], "action": "none", "message": "No berth window found, so no arrival time to optimise against."}
    eta = parse_dt(st["eta"])
    target = ready - timedelta(hours=1)
    hours_left = (target - now).total_seconds() / 3600
    nm = st["remaining_nm"]
    cur = st["speed_kn"]
    d_t, d_kn = v["fuel_t_day"], v["design_speed_kn"]
    if hours_left <= 0:
        return {"vessel": v["name"], "action": "maintain_speed", "message": "The berth window is already open; no benefit from slowing."}
    need = nm / hours_left
    wait_h = max((ready - eta).total_seconds() / 3600, 0)
    if wait_h < 2 or need >= cur * 0.97:
        return {"vessel": v["name"], "action": "maintain_speed", "current_speed_kn": cur, "berth_ready_utc": iso(ready), "waiting_hours_at_anchor": round(wait_h, 1),
                "message": "Current speed already matches the berth window." if need <= d_kn else f"Berth window cannot be met: {need:.1f} kn needed exceeds design speed."}
    new = _clamp(need, 0.6 * d_kn, cur)
    arrive = now + timedelta(hours=nm / new)
    f_now = fuel_per_day(d_t, d_kn, cur) * (nm / cur) / 24
    f_new = fuel_per_day(d_t, d_kn, new) * (nm / new) / 24
    aux = aux_per_day(v["gt"], v["type"]) * wait_h / 24
    saved = (f_now - f_new) + aux
    return {"vessel": v["name"], "action": "reduce_speed", "port": dest["name"], "current_speed_kn": cur, "recommended_speed_kn": round(new, 1), "remaining_nm": nm,
            "berth_ready_utc": iso(ready), "arrival_utc": iso(arrive), "waiting_hours_avoided": round(wait_h, 1), "fuel_saved_t": round(saved, 1),
            "co2_avoided_t": round(saved * CO2_FACTOR["VLSFO"], 1), "note": "Speed changes are a recommendation. The Master decides, subject to safety and the charter party."}


def _bunker(ds: Dataset, port: dict | None, fuel: str) -> tuple[float | None, str]:
    rows = [r for r in ds.t["bunker_prices"] if r["fuel"] == fuel]
    if port:
        for r in rows:
            if r["port_id"] == port["id"]:
                return r["price_usd_t"], port["name"]
    return (round(sum(r["price_usd_t"] for r in rows) / len(rows), 1), "hub average") if rows else (None, "n/a")


def t_bunker_prices(ds: Dataset, a: dict, now: datetime) -> dict:
    p = ds.find_port(a["port"]) if a.get("port") else None
    if a.get("port") and not p:
        raise ToolError(f"Port '{a['port']}' not found.")
    rows = [r for r in ds.t["bunker_prices"] if not p or r["port_id"] == p["id"]]
    if p and not rows:
        return {"port": p["name"], "message": "No bunker quotes for this port. Nearest hubs: Singapore, Fujairah, Rotterdam."}
    return {"as_of_utc": iso(max(r["as_of"] for r in rows)), "currency": "USD per tonne",
            "prices": sorted(({"port": ds.ports[r["port_id"]]["name"], "fuel": r["fuel"], "usd_per_t": r["price_usd_t"]} for r in rows), key=lambda x: (x["fuel"], x["usd_per_t"]))}


def t_voyage_estimate(ds: Dataset, a: dict, now: datetime) -> dict:
    o, d = _need_port(ds, a["origin"]), _need_port(ds, a["destination"])
    v = _need_vessel(ds, a["vessel"]) if a.get("vessel") else None
    fuel = (a.get("fuel") or "VLSFO").upper()
    route = ds.route(o, d)
    nm = sr.polyline_nm(route)
    if v:
        d_t, d_kn, gt, vt, dwt = v["fuel_t_day"], v["design_speed_kn"], v["gt"], v["type"], v["dwt"]
        speed = float(a.get("speed_kn") or round(d_kn * 0.85, 1))
    else:
        vt, dwt = "bulk", 80000
        d_t, d_kn = design_profile(vt, dwt)
        gt = 45000
        speed = float(a.get("speed_kn") or 13.0)
    days = nm / speed / 24
    me, aux = fuel_per_day(d_t, d_kn, speed) * days, aux_per_day(gt, vt) * days
    total = me + aux
    price, price_at = _bunker(ds, o, fuel if fuel in ("VLSFO", "MGO") else "VLSFO")
    co2 = total * CO2_FACTOR.get(fuel, 3.151)
    return {"origin": o["name"], "destination": d["name"], "vessel": v["name"] if v else "generic bulk carrier (80,000 dwt)", "distance_nm": round(nm), "speed_kn": speed,
            "sailing_days": round(days, 1), "eta_if_departing_now_utc": iso(now + timedelta(days=days)), "fuel_t": round(total, 1), "fuel_type": fuel, "bunker_price_usd_t": price, "bunker_price_basis": price_at,
            "fuel_cost_usd": round(total * price) if price else None, "co2_t": round(co2, 1), "via": sr.route_via(ds.hub(o), ds.hub(d)),
            "note": "Distance follows the standard sea-lane network. Excludes canal tolls, port charges and weather routing."}


def t_emissions_estimate(ds: Dataset, a: dict, now: datetime) -> dict:
    v = _need_vessel(ds, a["vessel"]) if a.get("vessel") else None
    vt = v["type"] if v else (a.get("vessel_type") or "container").lower()
    dwt = float(v["dwt"] if v else a.get("dwt") or 80000)
    nm = float(a["distance_nm"])
    d_t, d_kn = (v["fuel_t_day"], v["design_speed_kn"]) if v else design_profile(vt, dwt)
    speed = float(a.get("speed_kn") or round(d_kn * 0.85, 1))
    gt = v["gt"] if v else dwt * 0.55
    days = nm / speed / 24
    fuel = fuel_per_day(d_t, d_kn, speed) * days + aux_per_day(gt, vt) * days
    ftype = (a.get("fuel") or "VLSFO").upper()
    co2 = fuel * CO2_FACTOR.get(ftype, 3.151)
    cii = cii_rating(co2, dwt, nm, vt, int(a.get("year") or 2026))
    alt = []
    for s in (speed - 2, speed + 2):
        if 6 <= s <= d_kn * 1.05:
            f2 = fuel_per_day(d_t, d_kn, s) * (nm / s / 24) + aux_per_day(gt, vt) * (nm / s / 24)
            alt.append({"speed_kn": round(s, 1), "fuel_t": round(f2, 1), "co2_t": round(f2 * CO2_FACTOR.get(ftype, 3.151), 1), "days": round(nm / s / 24, 1)})
    return {"vessel": v["name"] if v else None, "vessel_type": vt, "dwt": dwt, "distance_nm": nm, "speed_kn": speed, "sailing_days": round(days, 1), "fuel_t": round(fuel, 1), "fuel_type": ftype,
            "co2_t": round(co2, 1), "cii": cii, "speed_alternatives": alt, "note": "Indicative single-voyage figures. Annual CII is calculated from verified fuel records under IMO DCS."}


def _days_to(d: str, today: date) -> int:
    return (date.fromisoformat(d) - today).days


def t_compliance_screen(ds: Dataset, a: dict, now: datetime) -> dict:
    v = _need_vessel(ds, a["vessel"])
    today = now.date()
    certs, flags, points = [], [], 0
    for c in sorted(ds.certs_by_vessel.get(v["id"], []), key=lambda x: x["expires_on"]):
        left = _days_to(c["expires_on"], today)
        state = "expired" if left < 0 else "expires_within_30_days" if left <= 30 else "expires_within_90_days" if left <= 90 else "valid"
        certs.append({"certificate": c["name"], "issuer": c["issuer"], "expires_on": c["expires_on"], "days_left": left, "state": state})
        if state == "expired":
            flags.append(f"{c['name']} expired {-left} days ago")
            points += 3
        elif state == "expires_within_30_days":
            flags.append(f"{c['name']} expires in {left} days")
            points += 1
    since = today - timedelta(days=36 * 30)
    insp = [i for i in ds.psc_by_vessel.get(v["id"], []) if date.fromisoformat(i["inspected_on"]) >= since]
    detentions = sum(1 for i in insp if i["detained"])
    defs = sum(i["deficiencies"] for i in insp)
    if detentions:
        flags.append(f"{detentions} PSC detention(s) in the last 36 months")
        points += 3 * detentions
    if insp and defs / len(insp) > 4:
        flags.append(f"High deficiency rate: {defs / len(insp):.1f} per inspection")
        points += 1
    age = today.year - v["built_year"]
    if age >= 20:
        flags.append(f"Vessel age {age} years: older ships are prioritised for inspection")
        points += 1
    if v["watchlist"]:
        flags.append(f"Watchlist note: {v['watchlist']}")
        points += 3
    risk = "high" if points >= 5 else "medium" if points >= 2 else "low"
    actions = []
    if any("expired" in f for f in flags):
        actions.append("Obtain valid certificates (or an interim/short-term certificate) before accepting the call")
    if detentions or risk == "high":
        actions.append("Escalate to a human compliance officer before clearance")
    if v["watchlist"]:
        actions.append("Complete enhanced due diligence on ownership and trading pattern")
    if not actions:
        actions.append("No blocking issues found. Standard pre-arrival documents apply")
    return {"vessel": v["name"], "imo": v["imo"], "flag": v["flag"], "built_year": v["built_year"], "risk": risk, "risk_points": points, "flags": flags, "certificates": certs,
            "psc_last_36_months": {"inspections": len(insp), "deficiencies": defs, "detentions": detentions, "last_inspection": max((i["inspected_on"] for i in insp), default=None)},
            "recommended_actions": actions, "screening_basis": "Studio watchlist, certificate register and PSC history. Not a substitute for official sanctions-list screening."}


def t_port_cost_estimate(ds: Dataset, a: dict, now: datetime) -> dict:
    p = _need_port(ds, a["port"])
    gt = float(a["gt"])
    days = float(a.get("days_alongside", 2))
    tugs = int(a.get("tugs", 2))
    moves = int(a.get("movements", 2))
    lines, total = [], 0.0
    for t in ds.tariffs_by_port.get(p["id"], []):
        amt = {"per_gt": t["rate_usd"] * gt, "per_gt_day": t["rate_usd"] * gt * days, "per_movement": t["rate_usd"] * moves,
               "per_tug_movement": t["rate_usd"] * tugs * moves, "flat": t["rate_usd"]}.get(t["basis"], 0.0)
        amt = max(amt, t["min_charge_usd"])
        total += amt
        lines.append({"item": t["item"], "basis": t["basis"].replace("_", " "), "rate_usd": t["rate_usd"], "amount_usd": round(amt)})
    return {"port": p["name"], "gt": gt, "days_alongside": days, "tugs": tugs, "movements": moves, "lines": lines, "total_usd": round(total),
            "excludes": "cargo handling, taxes, canal fees, provisions, crew changes and extraordinary services"}


def _hours_excluding(start: datetime, end: datetime, excluded: set[date], sundays: bool) -> float:
    total, cur = 0.0, start
    while cur < end:
        nxt = min(datetime.combine(cur.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC), end)
        if not ((sundays and cur.weekday() == 6) or cur.date() in excluded):
            total += (nxt - cur).total_seconds() / 3600
        cur = nxt
    return total


def t_laytime_calculate(ds: Dataset, a: dict, now: datetime) -> dict:
    allowed = float(a["laytime_allowed_hours"])
    nor = parse_dt(a["nor_tendered"])
    done = parse_dt(a["completed_operations"])
    started = parse_dt(a.get("commenced_operations"))
    notice = float(a.get("notice_time_hours", 6))
    dem, desp = float(a["demurrage_rate_usd_day"]), float(a.get("despatch_rate_usd_day") or float(a["demurrage_rate_usd_day"]) / 2)
    terms = (a.get("terms") or "SHINC").upper()
    excluded = {date.fromisoformat(x) for x in (a.get("excluded_dates") or [])}
    deduct = float(a.get("deductions_hours", 0))
    commence = nor + timedelta(hours=notice)
    if started and started < commence:
        commence = started
    if done <= commence:
        raise ToolError("Completion of operations must be after laytime commences.")
    gross = (done - commence).total_seconds() / 3600
    used = _hours_excluding(commence, done, excluded, terms == "SHEX") - deduct
    used = max(used, 0.0)
    diff = allowed - used
    out = {"laytime_commenced_utc": iso(commence), "operations_completed_utc": iso(done), "terms": terms, "elapsed_hours": round(gross, 2), "excluded_hours": round(gross - used - deduct, 2),
           "deductions_hours": deduct, "laytime_used_hours": round(used, 2), "laytime_allowed_hours": allowed}
    if diff < 0:
        out.update({"result": "demurrage", "excess_hours": round(-diff, 2), "amount_usd": round(-diff / 24 * dem, 2), "rate_usd_day": dem})
    else:
        out.update({"result": "despatch", "saved_hours": round(diff, 2), "amount_usd": round(diff / 24 * desp, 2), "rate_usd_day": desp})
    out["note"] = "Once on demurrage, always on demurrage: exceptions do not apply after laytime has expired unless the charter party says otherwise. Check the governing clauses."
    return out


_NOTIFY = {"minor": ["Harbour master", "Vessel agent"], "serious": ["Harbour master", "Vessel agent", "Flag state administration", "P&I club"],
           "major": ["Harbour master", "Vessel agent", "Flag state administration", "P&I club", "Marine accident investigation authority"]}


def t_incident_log(ds: Dataset, a: dict, now: datetime) -> dict:
    sev = (a.get("severity") or "minor").lower()
    if sev not in _NOTIFY:
        raise ToolError("severity must be minor, serious or major.")
    v = ds.find_vessel(a["vessel"])
    port = ds.find_port(a.get("port")) if a.get("port") else None
    with ds._lock:
        seq = len(ds.t["incidents"]) + 1
        ref = f"INC-{now.strftime('%y%m%d')}-{seq:04d}"
        rec = {"id": None, "reference": ref, "vessel_name": v["name"] if v else str(a["vessel"]), "port_name": port["name"] if port else "", "category": a["category"],
               "severity": sev, "description": a["description"], "status": "logged", "reported_at": now}
        ds.t["incidents"].append(rec)
    if ds.sink:
        ds.sink(rec)
    notify = list(_NOTIFY[sev])
    if re.search(r"oil|spill|pollut|sheen|discharge", f"{a['category']} {a['description']}", re.I):
        notify.append("Pollution response authority (MARPOL)")
    return {"reference": rec["reference"], "vessel": rec["vessel_name"], "port": rec["port_name"] or None, "category": a["category"], "severity": sev, "status": "logged", "logged_at_utc": iso(now), "notify": notify}


def t_incident_history(ds: Dataset, a: dict, now: datetime) -> dict:
    name = ds.find_vessel(a["vessel"])["name"] if a.get("vessel") and ds.find_vessel(a["vessel"]) else a.get("vessel")
    rows = [r for r in ds.t["incidents"] if not name or r["vessel_name"].lower() == str(name).lower()]
    rows.sort(key=lambda r: r["reported_at"], reverse=True)
    lim = int(a.get("limit", 10))
    return {"count": len(rows), "incidents": [{"reference": r["reference"], "vessel": r["vessel_name"], "port": r["port_name"], "category": r["category"], "severity": r["severity"], "reported_utc": iso(r["reported_at"]), "summary": r["description"][:160]} for r in rows[:lim]]}


def _p(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


_S = {"type": "string"}
_N = {"type": "number"}

BUILTIN_TOOLS: dict[str, dict] = {
    "vessel_lookup": {"label": "Vessel lookup", "category": "Fleet & voyage", "fn": t_vessel_lookup,
                      "description": "Look up a vessel by IMO, MMSI or name: particulars, ownership, live position, current voyage and berth.",
                      "parameters": _p({"vessel": {**_S, "description": "IMO number, MMSI or vessel name"}}, ["vessel"])},
    "predict_eta": {"label": "ETA prediction", "category": "Fleet & voyage", "fn": t_predict_eta,
                    "description": "Predict when a vessel under way will arrive, using remaining sea distance, speed and weather at the port.",
                    "parameters": _p({"vessel": _S, "port": {**_S, "description": "Optional port other than the current destination"}, "speed_kn": {**_N, "description": "Optional speed override in knots"}}, ["vessel"])},
    "voyage_estimate": {"label": "Voyage estimate", "category": "Fleet & voyage", "fn": t_voyage_estimate,
                        "description": "Estimate sea distance, sailing time, bunker burn and cost, and CO2 between two ports, optionally for a specific vessel.",
                        "parameters": _p({"origin": _S, "destination": _S, "vessel": {**_S, "description": "Optional vessel (IMO or name)"}, "speed_kn": _N, "fuel": {**_S, "description": "VLSFO (default), MGO or HFO"}}, ["origin", "destination"])},
    "bunker_prices": {"label": "Bunker prices", "category": "Fleet & voyage", "fn": t_bunker_prices,
                      "description": "Current VLSFO and MGO bunker prices at a port, or at all bunkering hubs.",
                      "parameters": _p({"port": {**_S, "description": "Optional port name"}})},
    "port_info": {"label": "Port information", "category": "Port operations", "fn": t_port_info,
                  "description": "Port particulars: draft and length limits, pilotage, VTS, working hours, berths by type, tugs, pilots and current conditions.",
                  "parameters": _p({"port": {**_S, "description": "Port name or UN/LOCODE"}}, ["port"])},
    "port_arrivals": {"label": "Port arrivals", "category": "Port operations", "fn": t_port_arrivals,
                      "description": "Vessels expected at a port within a time window, or already waiting at anchorage, with ETA, size and berth plan.",
                      "parameters": _p({"port": _S, "hours_ahead": {"type": "integer", "description": "Window in hours (default 48)"}, "vessel_type": {**_S, "description": "container, bulk, tanker, general or ro-ro"}}, ["port"])},
    "berth_availability": {"label": "Berth availability", "category": "Port operations", "fn": t_berth_availability,
                           "description": "Find berth windows that fit a vessel's length and draft, with tug and pilot availability for each window.",
                           "parameters": _p({"port": _S, "loa_m": {**_N, "description": "Length overall in metres"}, "draft_m": {**_N, "description": "Arrival draft in metres"}, "cargo_type": {**_S, "description": "container, bulk, tanker, general or ro-ro"},
                                             "stay_hours": {**_N, "description": "Expected time alongside (default 24)"}, "hours_ahead": {"type": "integer", "description": "Search window in hours (default 72)"}, "from_utc": {**_S, "description": "Search start, YYYY-MM-DD HH:MM UTC (default now)"}}, ["port", "loa_m", "draft_m"])},
    "marine_weather": {"label": "Marine weather", "category": "Port operations", "fn": t_marine_weather,
                       "description": "Wind, swell, visibility and tide at a port now and over the next 72 hours, checked against pilotage limits.",
                       "parameters": _p({"port": _S, "hours_ahead": {"type": "integer", "description": "Forecast horizon in hours (0-72)"}}, ["port"])},
    "jit_arrival_advice": {"label": "Just-in-time arrival", "category": "Port operations", "fn": t_jit_arrival_advice,
                           "description": "Recommend a speed so a vessel arrives as its berth becomes free, with fuel and CO2 saved versus waiting at anchor.",
                           "parameters": _p({"vessel": _S, "berth_ready_utc": {**_S, "description": "Optional override, YYYY-MM-DD HH:MM UTC"}}, ["vessel"])},
    "emissions_estimate": {"label": "Emissions & CII", "category": "Sustainability", "fn": t_emissions_estimate,
                           "description": "Fuel, CO2 and an indicative IMO CII rating (A-E) for a voyage, with the effect of speeding up or slowing down.",
                           "parameters": _p({"distance_nm": _N, "vessel": {**_S, "description": "Optional vessel (IMO or name) for exact particulars"}, "vessel_type": {**_S, "description": "container, bulk, tanker, general or ro-ro (when no vessel given)"}, "speed_kn": _N, "dwt": _N, "fuel": _S, "year": {"type": "integer"}}, ["distance_nm"])},
    "compliance_screen": {"label": "Compliance screen", "category": "Compliance", "fn": t_compliance_screen,
                          "description": "Screen a vessel: certificate expiry, PSC detentions and deficiencies, age and watchlist notes, with a risk level and actions.",
                          "parameters": _p({"vessel": _S}, ["vessel"])},
    "port_cost_estimate": {"label": "Port cost estimate", "category": "Commercial", "fn": t_port_cost_estimate,
                           "description": "Pro-forma port disbursement estimate from the port's tariff: dues, pilotage, towage, mooring, berth hire and agency fee.",
                           "parameters": _p({"port": _S, "gt": {**_N, "description": "Gross tonnage"}, "days_alongside": _N, "tugs": {"type": "integer"}, "movements": {"type": "integer", "description": "Pilot/tug movements (default 2: in and out)"}}, ["port", "gt"])},
    "laytime_calculate": {"label": "Laytime & demurrage", "category": "Commercial", "fn": t_laytime_calculate,
                          "description": "Calculate laytime used, demurrage or despatch from NOR, operations times, allowed laytime, terms (SHINC/SHEX) and rates.",
                          "parameters": _p({"laytime_allowed_hours": _N, "nor_tendered": {**_S, "description": "YYYY-MM-DD HH:MM UTC"}, "completed_operations": {**_S, "description": "YYYY-MM-DD HH:MM UTC"}, "commenced_operations": {**_S, "description": "Optional, YYYY-MM-DD HH:MM UTC"},
                                            "notice_time_hours": {**_N, "description": "Notice time after NOR (default 6)"}, "demurrage_rate_usd_day": _N, "despatch_rate_usd_day": {**_N, "description": "Default: half the demurrage rate"},
                                            "terms": {**_S, "description": "SHINC (default) or SHEX"}, "excluded_dates": {"type": "array", "items": _S, "description": "Holidays, YYYY-MM-DD"}, "deductions_hours": {**_N, "description": "Hours excepted, e.g. weather or shifting"}},
                                           ["laytime_allowed_hours", "nor_tendered", "completed_operations", "demurrage_rate_usd_day"])},
    "incident_log": {"label": "Incident log", "category": "Compliance", "fn": t_incident_log,
                     "description": "Record an incident against a vessel and get the severity-based notification list.",
                     "parameters": _p({"vessel": _S, "category": {**_S, "description": "e.g. mooring, collision, pollution, injury, cargo damage"}, "description": _S, "severity": {"type": "string", "enum": ["minor", "serious", "major"]}, "port": _S}, ["vessel", "category", "description"])},
    "incident_history": {"label": "Incident history", "category": "Compliance", "fn": t_incident_history,
                         "description": "Recent logged incidents, for one vessel or across the register.",
                         "parameters": _p({"vessel": {**_S, "description": "Optional vessel name or IMO"}, "limit": {"type": "integer"}})},
}


def catalog() -> list[dict]:
    return [{"key": k, "name": t["label"], "category": t["category"], "description": t["description"], "parameters": t["parameters"]} for k, t in BUILTIN_TOOLS.items()]


def _coerce(schema: dict, args: dict) -> dict:
    out = dict(args)
    props = schema.get("properties", {})
    for k, spec in props.items():
        if k in out and out[k] is not None:
            try:
                if spec.get("type") == "number":
                    out[k] = float(out[k])
                elif spec.get("type") == "integer":
                    out[k] = int(float(out[k]))
            except (TypeError, ValueError):
                raise ToolError(f"Parameter '{k}' must be a {spec['type']}.")
    missing = [r for r in schema.get("required", []) if out.get(r) in (None, "")]
    if missing:
        raise ToolError(f"Missing required parameter(s): {', '.join(missing)}.")
    return out


coerce_args = _coerce


def run_builtin(ds: Dataset, key: str, args: dict, now: datetime | None = None) -> dict:
    tool = BUILTIN_TOOLS.get(key)
    if not tool:
        return {"error": f"Unknown built-in tool '{key}'."}
    try:
        return tool["fn"](ds, _coerce(tool["parameters"], args or {}), now or utcnow())
    except ToolError as e:
        return {"error": str(e)}
    except (ValueError, KeyError, TypeError) as e:
        return {"error": f"Could not run {key}: {e}"}


# The AcquaMinds agents' tools for the Port of Barcelona (Nova, Helm, Echo, Compass, Beacon, Tide, Gateway).
# The module adds them to BUILTIN_TOOLS when it loads; importing it here makes them part of every runtime.
from . import acquaminds  # noqa: E402,F401
