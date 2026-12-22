"""Maritime operational database: ports, berths, fleet, voyages, bookings, compliance records and tariffs.

The register is generated from a fixed random seed, so every environment starts with the same ports and
fleet, and `roll()` keeps it current: it plans each vessel's next leg, fills the coming days of berth traffic
and moves bunker quotes. Replace this module with connectors to your own AIS, terminal-operating or ERP
systems to run the same agents on live operations.
"""
from __future__ import annotations

import bisect
import math
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.orm import Session

from app.models import (BerthBooking, Berth, BunkerPrice, Incident, Port, PortResource, PortTariff, PscInspection, Setting,
                        Vessel, VesselCertificate, Voyage)
from app.runtime import maritime_core as mc
from app.runtime import sea_routes as sr

UTC = timezone.utc
H = timedelta(hours=1)
TURN = timedelta(hours=1.5)
BG_HORIZON_H = 96
BG_LOOKBACK_H = 36

# code, name, country, lat, lon, timezone, max draft m, max LOA m, VTS, hours, tide m, wind kn, wave m, season, pilot wind kn, pilot wave m, cost index, berths, note
_PORTS = [
    ("NLRTM", "Rotterdam", "NL", 51.95, 4.05, "Europe/Amsterdam", 22.0, 400, "VHF 14", "24/7", 1.8, 13, 1.0, 0.25, 35, 3.5, 1.30, "C7 B3 T4 G2 R1", "Europe's largest port. Deep-draught vessels use the tidal window; gasoil bunkering at anchor."),
    ("BEANR", "Antwerp", "BE", 51.26, 4.38, "Europe/Brussels", 15.5, 400, "VHF 12", "24/7", 4.5, 11, 0.6, 0.25, 35, 3.0, 1.25, "C5 B2 T3 G3 R1", "Scheldt pilotage with tidal windows; lock transit needed for dock-basin berths."),
    ("DEHAM", "Hamburg", "DE", 53.54, 9.97, "Europe/Berlin", 14.5, 400, "VHF 14", "24/7", 3.6, 12, 0.6, 0.25, 35, 3.0, 1.25, "C5 B2 T2 G2 R1", "Elbe passage of about 60 nm; permitted draught depends on the tide."),
    ("SEGOT", "Gothenburg", "SE", 57.69, 11.90, "Europe/Stockholm", 13.0, 300, "VHF 13", "24/7", 0.3, 13, 0.9, 0.30, 35, 3.5, 1.35, "C2 B1 T3 G2 R2", "Scandinavia's largest port; the oil harbour handles most of Sweden's crude imports."),
    ("FIHEL", "Helsinki", "FI", 60.16, 24.95, "Europe/Helsinki", 11.0, 250, "VHF 10", "24/7", 0.2, 11, 0.7, 0.35, 30, 2.5, 1.30, "C2 B1 T1 G2 R2", "Winter ice-class advisory December to March, with icebreaker assistance."),
    ("GBFXT", "Felixstowe", "GB", 51.96, 1.32, "Europe/London", 14.5, 400, "VHF 14", "24/7", 3.6, 14, 1.0, 0.30, 35, 3.5, 1.25, "C6 G1 R1", "UK's busiest container gateway; Harwich Haven pilotage."),
    ("ESVLC", "Valencia", "ES", 39.44, -0.32, "Europe/Madrid", 16.0, 400, "VHF 12", "24/7", 0.3, 11, 0.9, 0.25, 32, 3.0, 0.95, "C5 B1 T1 G2 R3", "Mediterranean hub; easterly levante winds can restrict berthing."),
    ("MAPTM", "Tanger Med", "MA", 35.89, -5.50, "Africa/Casablanca", 18.0, 400, "VHF 74", "24/7", 2.0, 14, 1.2, 0.30, 35, 3.5, 0.80, "C6 B1 T2 G1 R2", "Strait of Gibraltar transhipment hub; strong levante and poniente winds."),
    ("GRPIR", "Piraeus", "GR", 37.94, 23.62, "Europe/Athens", 17.0, 400, "VHF 12", "24/7", 0.3, 12, 0.8, 0.35, 33, 2.5, 0.95, "C4 B1 T1 G2 R2", "Eastern Mediterranean gateway; meltemi winds in summer."),
    ("EGPSD", "Port Said", "EG", 31.26, 32.30, "Africa/Cairo", 16.0, 400, "VHF 16", "24/7", 0.4, 12, 0.8, 0.20, 34, 2.5, 0.80, "C4 B2 T2 G1", "Northern Suez Canal entrance; canal transit slots are booked through the canal authority."),
    ("SAJED", "Jeddah", "SA", 21.49, 39.17, "Asia/Riyadh", 16.0, 400, "VHF 12", "24/7", 0.5, 11, 0.8, 0.15, 33, 2.5, 0.90, "C5 B2 T2 G2 R1", "Main Red Sea gateway; reef-lined approach, daylight pilotage for the largest vessels."),
    ("OMSLL", "Salalah", "OM", 16.94, 54.00, "Asia/Muscat", 18.0, 400, "VHF 12", "24/7", 2.8, 14, 1.6, 0.60, 32, 3.0, 0.85, "C4 B1 T1 G1", "Transhipment hub; southwest monsoon swell June to September can stop pilotage."),
    ("AEFJR", "Fujairah", "AE", 25.17, 56.36, "Asia/Dubai", 22.0, 400, "VHF 16", "24/7", 1.8, 10, 0.8, 0.20, 34, 2.5, 1.00, "B1 T6 G1", "Major bunkering and oil-storage hub outside the Strait of Hormuz."),
    ("AEJEA", "Jebel Ali", "AE", 25.01, 55.06, "Asia/Dubai", 17.0, 400, "VHF 69", "24/7", 1.8, 10, 0.6, 0.20, 34, 2.5, 1.05, "C6 B2 T1 G3 R2", "Largest port in the Middle East; shamal winds can interrupt operations."),
    ("INMUN", "Mundra", "IN", 22.74, 69.70, "Asia/Kolkata", 16.5, 400, "VHF 74", "24/7", 6.0, 12, 1.1, 0.40, 33, 3.0, 0.70, "C4 B3 T2 G1", "Large tidal range; pilotage runs on a tidal window."),
    ("INNSA", "Nhava Sheva", "IN", 18.95, 72.95, "Asia/Kolkata", 14.5, 366, "VHF 71", "24/7", 4.0, 10, 0.9, 0.50, 30, 3.0, 0.70, "C5 B1 T1 G1", "Largest Indian container port; monsoon restrictions June to September."),
    ("INCOK", "Cochin", "IN", 9.97, 76.27, "Asia/Kolkata", 14.5, 366, "VHF 14", "24/7", 1.0, 9, 0.9, 0.40, 30, 3.0, 0.65, "C2 B1 T2 G2", "International container transhipment terminal; monsoon swell at the entrance."),
    ("LKCMB", "Colombo", "LK", 6.95, 79.85, "Asia/Colombo", 18.0, 400, "VHF 12", "24/7", 0.7, 9, 1.0, 0.50, 30, 3.0, 0.75, "C5 B1 T1 G1", "South Asian transhipment hub with deep-water terminals inside the breakwater."),
    ("INMAA", "Chennai", "IN", 13.10, 80.30, "Asia/Kolkata", 15.0, 366, "VHF 12", "24/7", 1.0, 9, 0.9, 0.35, 30, 3.0, 0.65, "C3 B2 T2 G2 R3", "Vehicle export hub; cyclone season October to December."),
    ("INVTZ", "Visakhapatnam", "IN", 17.69, 83.30, "Asia/Kolkata", 18.0, 366, "VHF 12", "24/7", 1.2, 9, 0.9, 0.35, 30, 3.0, 0.65, "C1 B4 T2 G2", "Iron ore and coal exporter; cyclone season October to December."),
    ("MYPKG", "Port Klang", "MY", 3.00, 101.38, "Asia/Kuala_Lumpur", 17.0, 400, "VHF 88", "24/7", 4.5, 6, 0.4, 0.15, 30, 2.5, 0.75, "C6 B1 T1 G2 R1", "Strait of Malacca gateway; Sumatra squalls April to October."),
    ("SGSIN", "Singapore", "SG", 1.26, 103.84, "Asia/Singapore", 21.0, 400, "VHF 14", "24/7", 2.4, 7, 0.5, 0.15, 30, 2.5, 1.20, "C8 B2 T4 G2 R2", "World's busiest transhipment hub and bunkering port."),
    ("HKHKG", "Hong Kong", "HK", 22.30, 114.17, "Asia/Hong_Kong", 16.0, 400, "VHF 12", "24/7", 1.5, 11, 1.0, 0.35, 34, 3.0, 1.40, "C5 B1 T1 G1", "Typhoon season June to October; port operations stop under signal 8 or higher."),
    ("CNSHA", "Shanghai", "CN", 30.63, 122.06, "Asia/Shanghai", 16.0, 400, "VHF 09", "24/7", 3.0, 12, 1.2, 0.30, 34, 3.0, 0.90, "C8 B3 T3 G2 R2", "Deep-water Yangshan terminals; fog and typhoon delays are common."),
    ("CNNGB", "Ningbo-Zhoushan", "CN", 29.93, 121.85, "Asia/Shanghai", 22.0, 400, "VHF 08", "24/7", 3.5, 12, 1.2, 0.30, 34, 3.0, 0.90, "C6 B5 T4 G2", "World's busiest port by tonnage; deep-water jetties for the largest ore carriers."),
    ("KRPUS", "Busan", "KR", 35.10, 129.04, "Asia/Seoul", 17.0, 400, "VHF 12", "24/7", 1.2, 12, 1.1, 0.40, 33, 3.0, 1.00, "C6 B1 T2 G1 R2", "Northeast Asia transhipment hub; typhoon season August to September."),
    ("USLAX", "Los Angeles", "US", 33.73, -118.26, "America/Los_Angeles", 16.0, 400, "VHF 14", "24/7", 1.7, 9, 1.1, 0.25, 33, 3.0, 1.60, "C6 T2 G1 R2", "San Pedro Bay complex; anchorage queues in peak season."),
    ("USNYC", "New York / New Jersey", "US", 40.67, -74.05, "America/New_York", 15.2, 366, "VHF 12", "24/7", 1.5, 12, 0.8, 0.30, 33, 3.0, 1.55, "C5 B1 T3 G2 R2", "Verrazzano-Narrows air-draught limit applies to inbound vessels."),
    ("USSAV", "Savannah", "US", 32.08, -81.09, "America/New_York", 14.0, 366, "VHF 12", "24/7", 2.2, 10, 0.6, 0.30, 32, 3.0, 1.30, "C5 B1 G1 R1", "Savannah River approach is tide-dependent for deep-draught calls."),
    ("USHOU", "Houston", "US", 29.73, -95.27, "America/Chicago", 13.7, 366, "VHF 11", "24/7", 0.5, 11, 0.7, 0.30, 32, 3.0, 1.35, "C3 B2 T6 G2", "Houston Ship Channel; fog delays are common in winter."),
    ("BRSSZ", "Santos", "BR", -23.96, -46.30, "America/Sao_Paulo", 14.5, 366, "VHF 12", "24/7", 1.2, 10, 1.2, 0.25, 32, 3.0, 0.85, "C4 B3 T2 G2", "Latin America's largest port; cold-front swell closes the bar several days a year."),
    ("ZADUR", "Durban", "ZA", -29.87, 31.03, "Africa/Johannesburg", 12.5, 336, "VHF 12", "24/7", 1.8, 14, 1.5, 0.30, 34, 3.0, 0.75, "C3 B2 T2 G2 R2", "Africa's busiest container port; strong swell and south-westerly gales in winter."),
    ("AUMEL", "Melbourne", "AU", -37.83, 144.92, "Australia/Melbourne", 12.1, 336, "VHF 12", "24/7", 0.8, 13, 0.9, 0.25, 34, 3.0, 1.30, "C3 B1 T2 G2 R3", "Port Phillip Heads pilotage is compulsory; entrance restricted in strong swell."),
    ("AUSYD", "Sydney", "AU", -33.97, 151.21, "Australia/Sydney", 14.0, 336, "VHF 12", "24/7", 1.3, 11, 1.2, 0.25, 33, 3.0, 1.30, "C3 B1 T2 G1 R2", "Port Botany container terminals; pilot boarding off Botany Bay."),
]
_KIND = {"C": "container", "B": "bulk", "T": "tanker", "G": "general", "R": "ro-ro"}
_TERMINAL = {"container": "Container Terminal", "bulk": "Dry Bulk Terminal", "tanker": "Liquid Bulk Terminal", "general": "Multipurpose Quay", "ro-ro": "Ro-Ro Terminal"}
_PREFIX = {"container": "CT", "bulk": "BK", "tanker": "LB", "general": "MP", "ro-ro": "RR"}
_REGIME = {"NL": "Paris MoU", "BE": "Paris MoU", "DE": "Paris MoU", "SE": "Paris MoU", "FI": "Paris MoU", "GB": "Paris MoU", "ES": "Paris MoU", "GR": "Paris MoU",
           "MA": "Mediterranean MoU", "EG": "Mediterranean MoU", "SA": "Riyadh MoU", "OM": "Indian Ocean MoU", "AE": "Abu Dhabi MoU", "IN": "Indian Ocean MoU",
           "LK": "Indian Ocean MoU", "ZA": "Indian Ocean MoU", "MY": "Tokyo MoU", "SG": "Tokyo MoU", "HK": "Tokyo MoU", "CN": "Tokyo MoU", "KR": "Tokyo MoU",
           "AU": "Tokyo MoU", "US": "US Coast Guard", "BR": "Viña del Mar Agreement"}

# (type, class): dwt, loa, beam, draft, gt, service speed kn
_CLASSES = {
    ("container", "feeder"): (25000, 176, 27.0, 9.8, 18000, 17.5), ("container", "panamax"): (65000, 294, 32.3, 13.0, 54000, 22.0),
    ("container", "neo"): (120000, 366, 48.2, 14.8, 150000, 22.5), ("container", "ulcv"): (200000, 399, 61.0, 16.0, 232000, 22.0),
    ("bulk", "handy"): (35000, 180, 28.0, 10.0, 22000, 14.0), ("bulk", "supra"): (58000, 190, 32.2, 12.8, 33000, 14.0),
    ("bulk", "panamax"): (82000, 229, 32.3, 14.4, 43000, 14.2), ("bulk", "cape"): (180000, 292, 45.0, 18.2, 92000, 14.5),
    ("tanker", "mr"): (50000, 183, 32.2, 12.2, 30000, 14.0), ("tanker", "aframax"): (110000, 245, 42.0, 14.8, 62000, 14.5),
    ("tanker", "suezmax"): (160000, 274, 48.0, 16.8, 82000, 14.8), ("tanker", "vlcc"): (300000, 333, 60.0, 19.8, 160000, 15.0),
    ("general", "small"): (12000, 135, 21.0, 7.8, 9000, 13.0), ("general", "mid"): (28000, 170, 27.0, 10.0, 18000, 13.5),
    ("ro-ro", "pctc"): (12000, 200, 32.3, 9.0, 60000, 18.5),
}
_PLAN = [("container", "feeder", 12), ("container", "panamax", 8), ("container", "neo", 8), ("container", "ulcv", 3), ("bulk", "handy", 6), ("bulk", "supra", 7),
         ("bulk", "panamax", 6), ("bulk", "cape", 4), ("tanker", "mr", 8), ("tanker", "aframax", 6), ("tanker", "suezmax", 4), ("tanker", "vlcc", 2),
         ("general", "small", 6), ("general", "mid", 4), ("ro-ro", "pctc", 6)]
_NAMES = ["Aurora Meridian", "Baltic Voyager", "Cape Halyard", "Coral Pioneer", "Danube Crest", "Eclipse Harmony", "Fjord Navigator", "Golden Estuary", "Halcyon Bay", "Iberian Spirit",
          "Jade Horizon", "Kestrel Bay", "Laguna Star", "Marlin Express", "Nordic Tern", "Oceanic Sirius", "Pacific Corsair", "Quay Orchid", "Rhine Trader", "Solent Pioneer",
          "Tidewater Atlas", "Umber Harbour", "Valkyrie Sound", "Westerly Glory", "Xanthe Dawn", "Yare Mariner", "Zephyr Bay", "Arctic Solstice", "Boreal Crest", "Cobalt Tide",
          "Delphi Voyager", "Estuary Orion", "Falcon Reach", "Gannet Bay", "Helios Ranger", "Indigo Passage", "Juniper Sound", "Kingfisher Star", "Lyra Meridian", "Mistral Dawn",
          "Nautilus Crest", "Osprey Trader", "Polaris Bay", "Quartz Mariner", "Regent Tern", "Sable Horizon", "Triton Pioneer", "Ulysses Bay", "Vega Harmony", "Wren Voyager",
          "Aegean Corsair", "Brine Spirit", "Cirrus Bay", "Drake Passage", "Equinox Star", "Ferrous Glory", "Garnet Tide", "Harrier Crest", "Isle Meridian", "Jasper Express",
          "Kelp Voyager", "Lantern Bay",
          "Avalon Ranger", "Bluewater Crest", "Calder Passage", "Dolphin Reach", "Ember Tide", "Fathom Star", "Glacier Bay", "Harbour Light", "Ionian Pioneer", "Jutland Express",
          "Keystone Mariner", "Lagoon Crest", "Marsh Harrier", "Narwhal Bay", "Orchid Spirit", "Pelican Reach", "Quest Meridian", "Rowan Trader", "Saffron Tide", "Tern Harmony",
          "Umbria Star", "Vanguard Bay", "Whinchat Crest", "Yardarm Express", "Zenith Voyager", "Albatross Dawn", "Bering Pioneer", "Cormorant Sound", "Dune Meridian", "Egret Horizon"]
_BG_A = ["Amber", "Brightwater", "Canopus", "Dunmore", "Elbe", "Foxglove", "Granite", "Hawthorn", "Ivory", "Kittiwake", "Larch", "Mariner's", "Northern", "Oyster", "Pennant", "Quill", "Redwing", "Saffron", "Thistle", "Umbra"]
_BG_B = ["Dawn", "Trader", "Venture", "Carrier", "Pioneer", "Express", "Voyager", "Spirit", "Harmony", "Crest", "Reach", "Star"]
_OWNERS = ["Meridian Container Line", "Halcyon Bulk Carriers", "Northwind Tankers", "Aegean Horizon Maritime", "Pacifica Lines", "Coralis Marine", "Solstice Shipping",
           "Tidewater & Crane Shipping", "Atlas Ocean Services", "Borealis Oil Transport", "Cobalt Bay Shipping", "Sable Reach Lines"]
_MANAGERS = ["Harbourlight Ship Management", "Keel & Compass Management", "Meridian Technical Services", "Blue Anchor Crewing & Management", "Sextant Ship Management"]
_FLAGS = [("LR", 636), ("MH", 538), ("PA", 351), ("SG", 563), ("HK", 477), ("MT", 215), ("BS", 311), ("CY", 209), ("GR", 237), ("DK", 219), ("NO", 257), ("DE", 211), ("GB", 232), ("NL", 244)]
_CLASSES_SOC = ["DNV", "Lloyd's Register", "ABS", "Bureau Veritas", "ClassNK", "RINA", "Korean Register"]
_CARGO = {"container": ["Containers, general cargo", "Containers, reefer and dry", "Containers, transhipment"],
          "bulk": ["Iron ore", "Coal", "Grain", "Bauxite", "Fertiliser", "Steel coils"],
          "tanker": ["Crude oil", "Gasoil", "Naphtha", "Jet fuel", "Fuel oil", "Chemicals, parcel"],
          "general": ["Project cargo", "Steel products", "Forest products", "Machinery"], "ro-ro": ["Vehicles", "Rolling cargo"]}
_STAY = {"container": (14, 40), "bulk": (30, 90), "tanker": (20, 48), "general": (20, 60), "ro-ro": (8, 18)}
_BUNKER = {"SGSIN": 598, "AEFJR": 588, "NLRTM": 612, "BEANR": 616, "USHOU": 606, "GRPIR": 641, "EGPSD": 652, "MAPTM": 646, "KRPUS": 621, "CNSHA": 611, "HKHKG": 619,
           "USLAX": 662, "AEJEA": 608, "ZADUR": 702, "BRSSZ": 691, "MYPKG": 601, "USNYC": 667, "ESVLC": 631}
_CERTS = [("Safety Construction Certificate", "class"), ("Safety Equipment Certificate", "class"), ("Safety Radio Certificate", "class"), ("International Load Line Certificate", "class"),
          ("IOPP Certificate", "class"), ("IAPP Certificate", "class"), ("International Energy Efficiency Certificate", "class"), ("ISSC (Ship Security)", "flag"),
          ("Safety Management Certificate (ISM)", "flag"), ("Maritime Labour Convention Certificate", "flag"), ("P&I Certificate of Entry", "club")]
_WATCH = ["Ownership changed in the last 12 months; beneficial owner under review", "Repeated AIS gaps reported near the Gulf of Oman", "Flag moved to a higher-risk registry within 18 months",
          "Previous operator is on a regional watchlist; enhanced due diligence required"]


def imo_number(prefix6: int) -> str:
    s = str(prefix6)
    return s + str(sum(int(d) * w for d, w in zip(s, (7, 6, 5, 4, 3, 2))) % 10)


# --------------------------------------------------------------------------- planner
class Planner:
    """Plans voyages and berth calls against an in-memory view of the schedule.

    Managed-fleet calls have priority over filler traffic (other ships using the quay): a fleet booking
    displaces any filler call it overlaps, and filler traffic only fills the gaps left around the fleet.
    """

    def __init__(self, ports: list[dict], berths: list[dict]):
        self.ports = {p["id"]: p for p in ports}
        self.berths_by_port: dict[int, list[dict]] = defaultdict(list)
        for b in berths:
            self.berths_by_port[b["port_id"]].append(b)
        self.fleet: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
        self.bg: dict[int, list[tuple[datetime, datetime, object]]] = defaultdict(list)
        self.displaced: list[object] = []
        self._dist: dict[tuple[int, int], float] = {}
        self.tier = {pid: (3.0 if len(self.berths_by_port[pid]) >= 14 else 1.8 if len(self.berths_by_port[pid]) >= 9 else 1.0) for pid in self.ports}

    # -- schedule
    def book(self, berth_id: int, etb: datetime, etd: datetime) -> None:
        bisect.insort(self.fleet[berth_id], (etb, etd))

    def book_bg(self, berth_id: int, etb: datetime, etd: datetime, ref: object = None) -> None:
        bisect.insort(self.bg[berth_id], (etb, etd, ref), key=lambda x: (x[0], x[1]))

    def distance_nm(self, a: int, b: int) -> float:
        key = (min(a, b), max(a, b))
        if key not in self._dist:
            pa, pb = self.ports[key[0]], self.ports[key[1]]
            route = sr.route_between((pa["lat"], pa["lon"], sr.HUBS.get(pa["unlocode"])), (pb["lat"], pb["lon"], sr.HUBS.get(pb["unlocode"])))
            self._dist[key] = sr.polyline_nm(route)
        return self._dist[key]

    @staticmethod
    def fits(b: dict, v: dict) -> bool:
        kind_ok = b["kind"] == v["type"] or (b["kind"] == "general" and v["type"] in ("general", "ro-ro"))
        return kind_ok and b["length_m"] >= v["loa_m"] + 15 and b["depth_m"] >= v["draft_m"] + 1.0

    def can_call(self, port_id: int, v: dict) -> bool:
        p = self.ports[port_id]
        return p["max_draft_m"] >= v["draft_m"] + 0.5 and p["max_loa_m"] >= v["loa_m"] and any(self.fits(b, v) for b in self.berths_by_port[port_id])

    def _first_start(self, berth_id: int, ready: datetime, stay: timedelta, with_bg: bool) -> datetime:
        slots = self.fleet[berth_id]
        if with_bg:
            slots = sorted(slots + [(s, e) for s, e, _ in self.bg[berth_id]])
        start = ready
        for s, e in slots:
            if e + TURN <= start:
                continue
            if s - TURN >= start + stay:
                break
            start = max(start, e + TURN)
        return start

    def allocate(self, port_id: int, v: dict, ready: datetime, stay_h: float) -> tuple[dict, datetime, datetime]:
        stay = timedelta(hours=stay_h)
        best = None
        for b in self.berths_by_port[port_id]:
            if not self.fits(b, v):
                continue
            cand = (self._first_start(b["id"], ready, stay, False), b["length_m"], b["id"])
            if best is None or cand < best[0]:
                best = (cand, b)
        berth = best[1] if best else max(self.berths_by_port[port_id], key=lambda x: x["length_m"])  # no suitable quay: use the longest
        start = best[0][0] if best else self._first_start(berth["id"], ready, stay, False)
        end = start + stay
        keep = []
        for s, e, ref in self.bg[berth["id"]]:  # filler traffic yields to the managed fleet
            if s < end + TURN and e + TURN > start:
                if ref is not None:
                    self.displaced.append(ref)
            else:
                keep.append((s, e, ref))
        self.bg[berth["id"]] = keep
        self.book(berth["id"], start, end)
        return berth, start, end

    # -- choosing legs
    def pick_port(self, v: dict, rng: random.Random, exclude: int | None = None, near: int | None = None) -> int:
        cands, weights = [], []
        for pid in self.ports:
            if pid == exclude or not self.can_call(pid, v):
                continue
            w = self.tier[pid]
            if near is not None:
                nm = self.distance_nm(near, pid)
                if v["dwt"] < 40000 or v["type"] in ("general", "ro-ro"):  # regional trades: feeders, coasters, car carriers
                    w *= 3.0 if nm <= 2600 else 0.25
                else:
                    w *= 1.0 if 450 <= nm <= 8500 else 0.2
            cands.append(pid)
            weights.append(w)
        if cands:
            return rng.choices(cands, weights)[0]
        if near is not None:  # nothing within the usual range: accept any port this vessel can call at
            return self.pick_port(v, rng, exclude=exclude)
        return rng.choice([pid for pid in self.ports if pid != exclude])

    def choose_leg(self, v: dict, origin: int, rng: random.Random) -> tuple[int, float, float]:
        dest = self.pick_port(v, rng, exclude=origin, near=origin)
        nm = self.distance_nm(origin, dest)
        speed = round(v["design_speed_kn"] * rng.uniform(0.62, 0.9), 1)
        return dest, nm, speed

    def plan_leg(self, v: dict, origin: int, depart: datetime, rng: random.Random, now: datetime, laden: bool | None = None) -> tuple[dict, dict]:
        dest, nm, speed = self.choose_leg(v, origin, rng)
        eta = depart + timedelta(hours=nm / speed)
        lo, hi = _STAY[v["type"]]
        stay = rng.uniform(lo, hi)
        wait = rng.uniform(2.0, 20.0) if rng.random() < 0.45 else 0.0  # queue for a berth at the anchorage
        berth, etb, etd = self.allocate(dest, v, eta + timedelta(hours=rng.uniform(1.0, 2.5) + wait), stay)
        laden = rng.random() < 0.82 if laden is None else laden
        cargo = rng.choice(_CARGO[v["type"]]) if laden or v["type"] in ("container", "general", "ro-ro") else "In ballast"
        voyage = {"vessel_id": v["id"], "origin_port_id": origin, "dest_port_id": dest, "departed_at": depart, "eta": eta, "speed_kn": speed, "cargo": cargo, "laden": laden}
        booking = {"berth_id": berth["id"], "vessel_id": v["id"], "vessel_name": v["name"], "etb": etb, "etd": etd,
                   "status": "provisional" if etb > now + timedelta(hours=40) and rng.random() < 0.5 else "confirmed"}
        return voyage, booking

    # -- background traffic
    def fill_background(self, berth: dict, start: datetime, end: datetime, rng: random.Random, now: datetime, names: list[str]) -> list[dict]:
        lo, hi = _STAY[berth["kind"]]
        mean = (lo + hi) / 2
        out, cursor = [], start
        while cursor < end:
            stay = timedelta(hours=rng.uniform(lo, hi))
            ready = cursor + timedelta(hours=rng.uniform(0.5, 1.2 * mean))
            s = self._first_start(berth["id"], ready, stay, True)
            if s >= end:
                break
            self.book_bg(berth["id"], s, s + stay)
            out.append({"berth_id": berth["id"], "vessel_id": None, "voyage_id": None, "vessel_name": rng.choice(names), "etb": s, "etd": s + stay,
                        "status": "provisional" if s > now + timedelta(hours=48) and rng.random() < 0.35 else "confirmed"})
            cursor = s + stay
        return out


def _bg_names(fleet: set[str]) -> list[str]:
    return [n for a in _BG_A for b in _BG_B if (n := f"{a} {b}") not in fleet]


# --------------------------------------------------------------------------- building the register
def _ports_and_berths(rng: random.Random) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    ports, berths, resources, tariffs = [], [], [], []
    for i, (code, name, cc, lat, lon, tz, draft, loa, vts, hours, tide, wind, wave, season, lw, lwv, cost, spec, note) in enumerate(_PORTS, start=1):
        ports.append({"id": i, "unlocode": code, "name": name, "country": cc, "lat": lat, "lon": lon, "timezone": tz, "max_draft_m": draft, "max_loa_m": float(loa),
                      "pilotage_compulsory": True, "vts_channel": vts, "working_hours": hours, "tide_range_m": tide, "climate_wind_kn": float(wind), "climate_wave_m": wave,
                      "season_amp": season, "limit_wind_kn": float(lw), "limit_wave_m": lwv, "notes": note})
        big = sum(int(t[1:]) for t in spec.split())
        large = loa >= 366
        for tok in spec.split():
            kind, n = _KIND[tok[0]], int(tok[1:])
            for k in range(1, n + 1):
                if kind == "container":
                    length, depth = (rng.uniform(320, 470) if large else rng.uniform(260, loa - 20)), draft + rng.uniform(0.8, 1.6)
                    code, terminal, cranes = f"CT{(k + 1) // 2}-{(k - 1) % 2 + 1}", f"{_TERMINAL[kind]} {(k + 1) // 2}", rng.randint(4, 8) if big >= 14 else rng.randint(3, 5)
                else:
                    length = {"bulk": rng.uniform(250, 360), "tanker": rng.uniform(250, 420), "general": rng.uniform(150, 230), "ro-ro": rng.uniform(200, 270)}[kind]
                    depth = {"bulk": draft + rng.uniform(0.2, 1.4), "tanker": draft + rng.uniform(0.6, 1.5), "general": draft - rng.uniform(1.5, 3.0), "ro-ro": draft - rng.uniform(1.0, 2.5)}[kind]
                    code, terminal, cranes = f"{_PREFIX[kind]}-{k}", _TERMINAL[kind], (rng.randint(0, 2) if kind == "bulk" else rng.randint(1, 3) if kind == "general" else 0)
                    if not large:
                        length = min(length, loa - 20)
                berths.append({"id": len(berths) + 1, "port_id": i, "code": code, "terminal": terminal, "kind": kind, "length_m": round(length), "depth_m": round(depth, 1), "cranes": cranes})
        tugs, pilots = (3 + big // 4, 4 + big // 3)
        for k in range(1, tugs + 1):
            resources.append({"id": len(resources) + 1, "port_id": i, "kind": "tug", "name": f"Tug T-{k:02d}", "capacity": float(rng.choice([55, 60, 70, 80, 90])), "busy_until": None})
        for k in range(1, pilots + 1):
            resources.append({"id": len(resources) + 1, "port_id": i, "kind": "pilot", "name": f"Pilot P-{k:02d}", "capacity": None, "busy_until": None})
        for k in range(1, 3):
            resources.append({"id": len(resources) + 1, "port_id": i, "kind": "mooring", "name": f"Mooring gang M-{k}", "capacity": None, "busy_until": None})
        for item, basis, base, minimum in (("Port dues", "per_gt", 0.26, 900), ("Pilotage", "per_movement", 2400, 0), ("Towage", "per_tug_movement", 2600, 0),
                                            ("Mooring and unmooring", "per_movement", 520, 0), ("Berth hire", "per_gt_day", 0.07, 400), ("Agency fee", "flat", 1500, 0)):
            tariffs.append({"id": len(tariffs) + 1, "port_id": i, "item": item, "basis": basis, "rate_usd": round(base * cost * rng.uniform(0.85, 1.15), 2), "min_charge_usd": float(minimum)})
    return ports, berths, resources, tariffs


def _fleet(rng: random.Random, now: datetime) -> list[dict]:
    vessels, names = [], list(_NAMES)
    rng.shuffle(names)
    for vtype, cls, n in _PLAN:
        dwt, loa, beam, draft, gt, spd = _CLASSES[(vtype, cls)]
        for _ in range(n):
            vid = len(vessels) + 1
            j = rng.uniform(0.96, 1.04)
            built = rng.choice([rng.randint(2012, 2024)] * 5 + [rng.randint(2004, 2011)] * 3 + [rng.randint(1999, 2003)])
            flag, mid = rng.choice(_FLAGS)
            design_t, design_kn = mc.design_profile(vtype, dwt * j)
            imo = imo_number(800000 + rng.randint(0, 99999) if built < 2000 else 900000 + rng.randint(0, 49999))
            while any(x["imo"] == imo for x in vessels):
                imo = imo_number(900000 + rng.randint(0, 49999))
            vessels.append({"id": vid, "imo": imo,
                            "mmsi": f"{mid}{rng.randint(100000, 999999)}", "name": names[vid - 1], "type": vtype, "flag": flag, "loa_m": round(loa * j, 1), "beam_m": round(beam * j, 1),
                            "draft_m": round(draft * j, 1), "gt": int(gt * j), "dwt": int(dwt * j), "built_year": built, "owner": rng.choice(_OWNERS), "manager": rng.choice(_MANAGERS),
                            "class_society": rng.choice(_CLASSES_SOC), "design_speed_kn": round(spd * rng.uniform(0.97, 1.03), 1), "fuel_t_day": design_t, "watchlist": ""})
    for v in rng.sample([x for x in vessels if x["built_year"] < 2012], 4):
        v["watchlist"] = rng.choice(_WATCH)
    return vessels


def _compliance(rng: random.Random, vessels: list[dict], ports: list[dict], now: datetime) -> tuple[list[dict], list[dict]]:
    today = now.date()
    psc, certs = [], []
    flagged_expired = set(rng.sample([v["id"] for v in vessels], 3))
    flagged_soon = set(rng.sample([v["id"] for v in vessels], 7))
    for v in vessels:
        age = today.year - v["built_year"]
        for _ in range(rng.randint(1, 4)):
            port = rng.choice(ports)
            when = today - timedelta(days=rng.randint(20, 1050))
            defs = max(0, int(rng.gauss(1.2 + age / 9, 1.6)))
            if v["watchlist"] and rng.random() < 0.5:
                defs += rng.randint(3, 8)
            detained = defs >= 9 or (v["watchlist"] != "" and defs >= 6 and rng.random() < 0.6)
            psc.append({"id": len(psc) + 1, "vessel_id": v["id"], "port_id": port["id"], "inspected_on": when.isoformat(), "regime": _REGIME.get(port["country"], "Tokyo MoU"),
                        "deficiencies": defs, "detained": detained,
                        "notes": "Detained: deficiencies clearly hazardous to safety, health or the environment" if detained else ("No deficiencies" if defs == 0 else f"{defs} deficiencies, none detainable")})
        for k, (name, who) in enumerate(_CERTS):
            issuer = {"class": v["class_society"], "flag": f"{v['flag']} flag administration", "club": "P&I club"}[who]
            span = {"class": 5 * 365, "flag": 5 * 365, "club": 365}[who]
            left = rng.randint(120, 1300) if who != "club" else rng.randint(60, 330)
            if v["id"] in flagged_expired and k == v["id"] % len(_CERTS):
                left = -rng.randint(3, 40)
            elif v["id"] in flagged_soon and k == (v["id"] * 3) % len(_CERTS):
                left = rng.randint(4, 28)
            exp = today + timedelta(days=left)
            certs.append({"id": len(certs) + 1, "vessel_id": v["id"], "name": name, "issuer": issuer, "issued_on": (exp - timedelta(days=span)).isoformat(), "expires_on": exp.isoformat()})
    return psc, certs


def _bunkers(ports: list[dict], rng: random.Random, now: datetime) -> list[dict]:
    by_code = {p["unlocode"]: p for p in ports}
    rows = []
    for code, base in _BUNKER.items():
        vlsfo = base * rng.uniform(0.985, 1.015)
        rows.append({"id": len(rows) + 1, "port_id": by_code[code]["id"], "fuel": "VLSFO", "price_usd_t": round(vlsfo, 1), "as_of": now})
        rows.append({"id": len(rows) + 1, "port_id": by_code[code]["id"], "fuel": "MGO", "price_usd_t": round(vlsfo * rng.uniform(1.38, 1.48), 1), "as_of": now})
    return rows


_INCIDENTS = [
    ("mooring", "minor", "Stern line parted during unberthing in a gusty crosswind; no injuries, line replaced before sailing."),
    ("cargo damage", "minor", "Water ingress found in two containers after heavy weather; surveyor appointed."),
    ("injury", "serious", "Crew member struck by a hatch cover during cargo operations; treated ashore and landed for medical care."),
    ("pollution", "serious", "Small oil sheen observed alongside during bunkering; operation stopped, absorbent boom deployed, authority informed."),
    ("equipment failure", "minor", "Shore crane breakdown delayed discharge by about nine hours."),
    ("navigation", "minor", "GNSS interference reported on approach; vessel switched to radar and visual fixes."),
    ("collision", "serious", "Contact with fender during berthing in strong wind; hull indentation above the waterline, class notified."),
    ("security", "minor", "Unauthorised boat approached the anchorage at night; port security alerted, vessel reported to the VTS."),
    ("machinery", "minor", "Main engine auxiliary blower fault; vessel delayed arrival by six hours to repair."),
    ("health", "minor", "Suspected food-borne illness among crew; port health authority informed before arrival."),
    ("pollution", "minor", "Garbage discharged outside the permitted area was recorded in the log; reception facility arranged."),
    ("grounding", "major", "Light grounding on a sandbank at the edge of the channel during a strong ebb; refloated on the next tide, no leakage found."),
    ("fire", "serious", "Fire in a galley extractor duct, extinguished by the crew within minutes; no injuries."),
    ("mooring", "minor", "Bollard failure on the quay; vessel moved to an adjacent berth."),
]


def _incidents(rng: random.Random, vessels: list[dict], ports: list[dict], now: datetime) -> list[dict]:
    rows, seq = [], defaultdict(int)
    for i, (cat, sev, desc) in enumerate(_INCIDENTS):
        when = now - timedelta(days=rng.uniform(1.0, 38.0) * (i + 1) / len(_INCIDENTS) * 1.4, hours=rng.uniform(0, 12))
        v, p = rng.choice(vessels), rng.choice(ports)
        day = when.strftime("%y%m%d")
        seq[day] += 1
        rows.append({"id": len(rows) + 1, "reference": f"INC-{day}-{900 + seq[day]:04d}", "vessel_name": v["name"], "port_name": p["name"], "category": cat, "severity": sev,
                     "description": desc, "status": rng.choice(["logged", "under review", "closed", "closed"]), "reported_at": when})
    return sorted(rows, key=lambda r: r["reported_at"])


def build_reference(now: datetime | None = None, seed: int = 20260101) -> dict[str, list[dict]]:
    """Return every reference table as plain row dicts (primary keys assigned, timestamps relative to `now`)."""
    now = now or datetime.now(UTC)
    rng = random.Random(seed)
    ports, berths, resources, tariffs = _ports_and_berths(rng)
    vessels = _fleet(rng, now)
    planner = Planner(ports, berths)
    bg = _bg_names({v["name"] for v in vessels})

    bookings: list[dict] = []
    voyages: list[dict] = []
    for v in vessels:
        rngv = random.Random(f"{seed}:{v['id']}")
        origin = planner.pick_port(v, rngv)
        dest, nm, speed = planner.choose_leg(v, origin, rngv)
        hours = nm / speed
        depart = now - timedelta(hours=hours * rngv.uniform(0.06, 0.94)) if rngv.random() < 0.74 else now - timedelta(hours=hours + rngv.uniform(0.3, 14))
        legs = []
        # the leg in progress (or just finished), preceded by two completed legs for history
        eta = depart + timedelta(hours=hours)
        lo, hi = _STAY[v["type"]]
        berth, etb, etd = planner.allocate(dest, v, eta + timedelta(hours=rngv.uniform(1.0, 2.5)), rngv.uniform(lo, hi))
        cur = {"vessel_id": v["id"], "origin_port_id": origin, "dest_port_id": dest, "departed_at": depart, "eta": eta, "speed_kn": speed,
               "cargo": rngv.choice(_CARGO[v["type"]]), "laden": True}
        legs.append((cur, {"berth_id": berth["id"], "vessel_id": v["id"], "vessel_name": v["name"], "etb": etb, "etd": etd, "status": "confirmed"}))
        arrive_by, dest_hist = depart - timedelta(hours=rngv.uniform(14, 40)), origin
        for _ in range(2):
            o = planner.pick_port(v, rngv, exclude=dest_hist, near=dest_hist)
            nm_h = planner.distance_nm(o, dest_hist)
            sp_h = round(v["design_speed_kn"] * rngv.uniform(0.62, 0.9), 1)
            dep_h = arrive_by - timedelta(hours=nm_h / sp_h)
            legs.insert(0, ({"vessel_id": v["id"], "origin_port_id": o, "dest_port_id": dest_hist, "departed_at": dep_h, "eta": arrive_by, "speed_kn": sp_h,
                             "cargo": rngv.choice(_CARGO[v["type"]]), "laden": rngv.random() < 0.8}, None))
            arrive_by, dest_hist = dep_h - timedelta(hours=rngv.uniform(14, 40)), o
        for voy, bk in legs:
            voy["id"] = len(voyages) + 1
            voyages.append(voy)
            if bk:
                bk["voyage_id"] = voy["id"]
                bookings.append(bk)

    # make sure every vessel already has its next leg planned, then number the bookings
    _plan_ahead(planner, vessels, voyages, bookings, now, assign_ids=True)
    for b in berths:  # other ships using the quays, so berths look as busy as a real port's do
        for row in planner.fill_background(b, now - timedelta(hours=BG_LOOKBACK_H), now + timedelta(hours=BG_HORIZON_H), rng, now, bg):
            bookings.append({**row, "voyage_id": None})
    for i, bk in enumerate(sorted(bookings, key=lambda x: (x["berth_id"], x["etb"])), start=1):
        bk["id"] = i
    for r in rng.sample(resources, k=int(len(resources) * 0.3)):
        if r["kind"] != "mooring":
            r["busy_until"] = now + timedelta(hours=rng.uniform(0.5, 5.0))
    psc, certs = _compliance(rng, vessels, ports, now)
    return {"ports": ports, "berths": berths, "vessels": vessels, "voyages": voyages, "berth_bookings": bookings, "port_resources": resources, "psc_inspections": psc,
            "vessel_certificates": certs, "port_tariffs": tariffs, "bunker_prices": _bunkers(ports, rng, now), "incidents": _incidents(rng, vessels, ports, now)}


def _plan_ahead(planner: Planner, vessels: list[dict], voyages: list[dict], bookings: list[dict], now: datetime, assign_ids: bool, cap: int = 40) -> list[tuple[dict, dict]]:
    """Ensure each vessel's latest voyage departs after `now`. Returns the new (voyage, booking) pairs."""
    by_vessel: dict[int, list[dict]] = defaultdict(list)
    for voy in voyages:
        by_vessel[voy["vessel_id"]].append(voy)
    booking_for = {bk["voyage_id"]: bk for bk in bookings if bk.get("voyage_id")}
    created = []
    for v in vessels:
        last = max(by_vessel[v["id"]], key=lambda x: x["departed_at"])
        for n in range(cap):
            if last["departed_at"] > now:
                break
            bk = booking_for.get(last["id"]) if last.get("id") else booking_for.get(id(last))
            leave = (bk["etd"] if bk else last["eta"] + timedelta(hours=28)) + timedelta(minutes=30)
            rng = random.Random(f"roll:{v['id']}:{last.get('id', 0)}:{n}")
            voy, nbk = planner.plan_leg(v, last["dest_port_id"], leave, rng, now)
            if assign_ids:
                voy["id"] = len(voyages) + 1
                nbk["voyage_id"] = voy["id"]
                voyages.append(voy)
                bookings.append(nbk)
                booking_for[voy["id"]] = nbk
            else:
                voy["_bk"] = nbk
                booking_for[id(voy)] = nbk
            created.append((voy, nbk))
            last = voy
    return created


# --------------------------------------------------------------------------- database operations
_ORDER = [("ports", Port), ("berths", Berth), ("vessels", Vessel), ("voyages", Voyage), ("berth_bookings", BerthBooking), ("port_resources", PortResource),
          ("psc_inspections", PscInspection), ("vessel_certificates", VesselCertificate), ("port_tariffs", PortTariff), ("bunker_prices", BunkerPrice), ("incidents", Incident)]


def _reset_sequences(db: Session) -> None:
    if db.bind.dialect.name != "postgresql":
        return
    for _, model in _ORDER:
        t = model.__tablename__
        db.execute(text(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT MAX(id) FROM {t}), 1), (SELECT COUNT(*) FROM {t}) > 0)"))


def ensure_reference(db: Session, now: datetime | None = None) -> bool:
    """Create the operational register on first start. Returns True when it was created."""
    if db.scalar(select(func.count(Port.id))):
        return False
    data = build_reference(now)
    for name, model in _ORDER:
        rows = data[name]
        for i in range(0, len(rows), 500):
            db.execute(insert(model), rows[i:i + 500])
    db.add(Setting(key="maritime.background_until", value=((now or datetime.now(UTC)) + timedelta(hours=BG_HORIZON_H)).isoformat()))
    db.flush()
    _reset_sequences(db)
    db.commit()
    return True


def _rows(db: Session, model) -> list[dict]:
    return [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in db.scalars(select(model))]


def roll(db: Session, now: datetime | None = None) -> dict:
    """Advance the register to `now`: plan departures, extend berth traffic, prune history and move bunker quotes."""
    now = now or datetime.now(UTC)
    ports, berths, vessels = _rows(db, Port), _rows(db, Berth), _rows(db, Vessel)
    if not ports:
        return {"voyages": 0, "bookings": 0}
    planner = Planner(ports, berths)
    all_bookings = _rows(db, BerthBooking)
    for bk in all_bookings:
        if bk["vessel_id"] is None:
            planner.book_bg(bk["berth_id"], bk["etb"], bk["etd"], bk["id"])
        else:
            planner.book(bk["berth_id"], bk["etb"], bk["etd"])
    bookings = [bk for bk in all_bookings if bk["voyage_id"]]
    voyages = _rows(db, Voyage)
    new_v = new_b = 0
    for voy, bk in _plan_ahead(planner, vessels, voyages, bookings, now, assign_ids=False):
        voy.pop("_bk", None)
        row = Voyage(**voy)
        db.add(row)
        db.flush()
        db.add(BerthBooking(**{**bk, "voyage_id": row.id}))
        new_v += 1
        new_b += 1
        # later legs plan from this row's id, which the in-memory chain already tracks
    if planner.displaced:
        db.execute(delete(BerthBooking).where(BerthBooking.id.in_(planner.displaced)))
    # filler traffic for the newly exposed hours
    marker = db.get(Setting, "maritime.background_until")
    until = datetime.fromisoformat(marker.value) if marker else now
    start = max(until, now - timedelta(hours=BG_LOOKBACK_H))
    end = now + timedelta(hours=BG_HORIZON_H)
    if start < end:
        rng = random.Random(f"bg:{int(now.timestamp() // 3600)}")
        names = _bg_names({v["name"] for v in vessels})
        for b in berths:
            for bk in planner.fill_background(b, start, end, rng, now, names):
                db.add(BerthBooking(**bk))
                new_b += 1
        if marker:
            marker.value = end.isoformat()
        else:
            db.add(Setting(key="maritime.background_until", value=end.isoformat()))
    # prune history
    db.execute(delete(BerthBooking).where(BerthBooking.etd < now - timedelta(hours=48)))
    for v in vessels:
        old = list(db.scalars(select(Voyage.id).where(Voyage.vessel_id == v["id"]).order_by(Voyage.departed_at.desc()).offset(6)))
        if old:
            db.execute(delete(BerthBooking).where(BerthBooking.voyage_id.in_(old)))
            db.execute(delete(Voyage).where(Voyage.id.in_(old)))
    # bunker quotes drift a little each hour
    rng = random.Random(f"bunker:{int(now.timestamp() // 3600)}")
    code_of = {p["id"]: p["unlocode"] for p in ports}
    for row in db.scalars(select(BunkerPrice)):
        base = _BUNKER.get(code_of[row.port_id], 620) * (1.0 if row.fuel == "VLSFO" else 1.43)
        row.price_usd_t = round(min(max(row.price_usd_t * (1 + rng.gauss(0, 0.004)), base * 0.88), base * 1.12), 1)
        row.as_of = now
    for r in db.scalars(select(PortResource).where(PortResource.busy_until.is_not(None))):
        if r.busy_until <= now:
            r.busy_until = None
    db.commit()
    return {"voyages": new_v, "bookings": new_b}
