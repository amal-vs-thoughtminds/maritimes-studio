"""Sea-route network: waypoints, lanes and great-circle helpers. Standard library only.

The lanes were checked against coastline data so ships follow real shipping corridors
(Suez, Malacca, the Cape, Atlantic crossings...) instead of cutting across land.
"""
from __future__ import annotations

import heapq
import math

NODES = {
 # North-west Europe & Baltic
 "Western Approaches": (49.3, -5.5), "Dover Strait": (50.95, 1.45), "Thames Approach": (51.75, 2.2),
 "Scheldt Mouth": (51.5, 3.0), "North Sea South": (52.3, 3.4), "German Bight": (54.2, 7.2),
 "Jutland W": (56.5, 7.3), "Skagerrak": (57.9, 9.2), "Skagen": (57.95, 10.9), "Kattegat": (57.5, 11.6), "Kattegat S": (56.2, 12.2),
 "Oresund N": (56.05, 12.65), "Oresund S": (55.0, 12.95), "Baltic South": (54.75, 14.3), "Bornholm S": (54.55, 15.5), "Baltic SE": (55.7, 17.5), "Gotland E": (57.3, 19.9),
 "Baltic N": (58.9, 20.4), "Gulf of Finland W": (59.55, 22.3), "Gulf of Finland": (59.8, 24.3),
 # Iberia / Atlantic
 "Bay of Biscay": (46.0, -7.0), "Finisterre": (43.7, -10.2), "Portugal W": (39.0, -10.5),
 "Cape St Vincent": (36.6, -9.9), "Gulf of Cadiz": (36.3, -7.5), "Gibraltar": (35.95, -5.7), "Alboran": (36.1, -3.0),
 "Atlantic N1": (47.5, -30.0), "Atlantic N2": (43.0, -53.0), "New York Approach": (40.45, -73.5),
 "Madeira W": (32.8, -19.0), "Canaries W": (27.5, -19.5), "Cape Verde": (15.0, -26.5),
 "Atlantic S1": (34.5, -45.0), "Sargasso": (34.8, -68.0), "Savannah Approach": (31.9, -80.6),
 "Florida East": (28.0, -79.6), "Florida Straits": (25.7, -79.75), "Florida Straits S": (24.5, -80.0), "Keys S": (23.9, -81.8),
 "Gulf of Mexico": (26.5, -90.0), "Galveston Approach": (28.9, -94.4),
 # South Atlantic / Africa
 "Gulf of Guinea W": (5.0, -16.0), "Angola W": (-12.0, 3.0), "Namibia W": (-25.0, 9.0), "Cape W": (-35.0, 16.8),
 "Cape Agulhas": (-35.7, 20.3), "Agulhas E": (-35.3, 26.5), "Durban Approach": (-30.6, 31.8),
 "Brazil Offshore": (-9.0, -29.0), "Santos Approach": (-25.0, -43.5),
 # Mediterranean
 "Balearic S": (37.6, 0.8), "Valencia Approach": (39.2, 0.45), "Algeria N": (37.7, 8.0), "Sicily Channel": (37.4, 11.7),
 "Malta S": (35.3, 14.5), "Ionian": (35.0, 18.0), "Crete S": (34.3, 24.5), "Kythira Strait": (36.3, 23.1), "Saronic": (37.7, 23.6),
 "Port Said Approach": (31.6, 32.3),
 # Suez / Red Sea / Gulf of Aden
 "Suez Canal N": (31.2, 32.3), "Suez Canal Mid": (30.6, 32.3), "Suez": (29.95, 32.55), "Gulf of Suez": (28.6, 33.1),
 "Red Sea N": (27.4, 34.1), "Red Sea Mid": (22.0, 37.6), "Jeddah Approach": (21.5, 38.9), "Red Sea S": (16.0, 41.5),
 "Bab el Mandeb": (12.6, 43.3), "Gulf of Aden": (12.3, 46.0), "Guardafui": (12.9, 52.0),
 # Arabian Sea / Gulf
 "Salalah Approach": (16.3, 54.3), "Arabian Sea W": (14.5, 57.0), "Ras al Hadd E": (22.5, 61.0), "Gulf of Oman": (24.9, 58.5),
 "Fujairah Approach": (25.2, 56.7), "Gulf of Oman N": (25.9, 57.0), "Hormuz": (26.55, 56.4), "Persian Gulf": (26.2, 54.9), "Jebel Ali Approach": (25.4, 54.8),
 "Arabian Sea C": (15.5, 65.0), "Gulf of Kutch": (22.1, 68.4), "Mumbai Approach": (18.6, 72.3), "Arabian Sea S": (8.0, 70.0),
 # India / Sri Lanka / Bay of Bengal
 "Cochin Approach": (9.9, 75.7), "India SW": (7.0, 77.3), "Colombo Approach": (6.9, 79.4), "Sri Lanka SW": (5.7, 79.9), "Sri Lanka S": (5.3, 80.7), "Sri Lanka SE": (5.7, 82.1),
 "Bay of Bengal SW": (8.2, 83.2), "Chennai Approach": (13.0, 81.2), "Vizag Approach": (17.4, 83.9),
 "Indian Ocean C": (-12.0, 68.0), "Madagascar S": (-29.0, 45.0), "Great Channel": (6.0, 94.3),
 # Malacca / SE Asia
 "Malacca N": (5.8, 97.5), "Malacca C": (4.0, 99.6), "Klang Approach": (3.0, 100.8), "Malacca S": (1.9, 102.2), "Singapore Strait": (1.18, 103.8), "Horsburgh": (1.33, 104.45), "Natuna W": (1.0, 106.8),
 "SCS S": (6.0, 108.0), "Vietnam E": (11.0, 109.9), "Da Nang E": (16.0, 109.8), "Hainan E": (19.0, 112.0), "Hong Kong Approach": (21.9, 114.4),
 "Taiwan Strait": (24.2, 119.5), "East China Sea": (27.5, 122.8), "Ningbo Approach": (29.9, 122.7), "Shanghai Approach": (30.6, 122.6),
 "Jeju S": (32.6, 126.6), "Korea Strait": (34.0, 128.9), "Miyako Strait": (25.7, 126.4),
 # Pacific
 "Pacific W": (28.0, 135.0), "Pacific NW": (38.0, 152.0), "Pacific N": (47.0, 175.0), "Pacific NE": (47.5, -160.0), "Pacific E": (40.0, -135.0), "LA Approach": (33.55, -118.7),
 # Australia
 "Karimata N": (-1.2, 108.7), "Karimata": (-3.0, 109.0), "Java Sea": (-5.5, 111.8), "Lombok N": (-7.8, 115.6), "Lombok S": (-9.6, 115.8),
 "Indian Ocean SE": (-24.0, 108.0), "Cape Leeuwin": (-35.6, 114.2), "Bight": (-37.2, 128.0), "Bass W": (-39.3, 142.6), "Port Phillip": (-38.6, 144.6),
 "Bass E": (-39.3, 147.3), "Tasman Coast": (-37.5, 150.5), "Sydney Approach": (-33.9, 151.5),
}
CHAINS = [
 ["Western Approaches","Dover Strait","Thames Approach","North Sea South","German Bight","Jutland W","Skagerrak","Skagen","Kattegat","Kattegat S","Oresund N","Oresund S","Baltic South","Bornholm S","Baltic SE","Gotland E","Baltic N","Gulf of Finland W","Gulf of Finland"],
 ["Dover Strait","Scheldt Mouth","North Sea South"],
 ["Western Approaches","Bay of Biscay","Finisterre","Portugal W","Cape St Vincent","Gulf of Cadiz","Gibraltar","Alboran"],
 ["Western Approaches","Atlantic N1","Atlantic N2","New York Approach"],
 ["Portugal W","Madeira W","Canaries W","Cape Verde"],
 ["Madeira W","Atlantic S1","Sargasso","Savannah Approach"],
 ["New York Approach","Sargasso"],
 ["Savannah Approach","Florida East","Florida Straits","Florida Straits S","Keys S","Gulf of Mexico","Galveston Approach"],
 ["Cape Verde","Gulf of Guinea W","Angola W","Namibia W","Cape W","Cape Agulhas","Agulhas E","Durban Approach"],
 ["Cape Verde","Brazil Offshore","Santos Approach","Cape W"],
 ["Gulf of Guinea W","Brazil Offshore"],
 ["Alboran","Balearic S","Algeria N","Sicily Channel","Malta S","Ionian","Crete S","Port Said Approach"],
 ["Balearic S","Valencia Approach"],
 ["Ionian","Kythira Strait","Saronic"],
 ["Port Said Approach","Suez Canal N","Suez Canal Mid","Suez","Gulf of Suez","Red Sea N","Red Sea Mid","Red Sea S","Bab el Mandeb","Gulf of Aden","Guardafui","Arabian Sea W"],
 ["Red Sea Mid","Jeddah Approach"],
 ["Guardafui","Salalah Approach"],
 ["Arabian Sea W","Ras al Hadd E","Gulf of Oman","Fujairah Approach"],
 ["Gulf of Oman","Gulf of Oman N","Hormuz","Persian Gulf","Jebel Ali Approach"],
 ["Arabian Sea W","Arabian Sea C","Gulf of Kutch"],
 ["Arabian Sea C","Mumbai Approach"],
 ["Arabian Sea C","Arabian Sea S","India SW","Sri Lanka SW","Sri Lanka S"],
 ["Arabian Sea S","Indian Ocean C"],
 ["Arabian Sea S","Cochin Approach","India SW"],
 ["India SW","Colombo Approach","Sri Lanka SW"],
 ["Sri Lanka S","Sri Lanka SE","Bay of Bengal SW","Chennai Approach","Vizag Approach"],
 ["Sri Lanka S","Great Channel"],
 ["Indian Ocean C","Great Channel"],
 ["Indian Ocean C","Sri Lanka S"],
 ["Agulhas E","Madagascar S","Indian Ocean C"],
 ["Great Channel","Malacca N","Malacca C","Klang Approach","Malacca S","Singapore Strait"],
 ["Singapore Strait","Horsburgh","SCS S","Vietnam E","Da Nang E","Hainan E","Hong Kong Approach"],
 ["Hainan E","Taiwan Strait","East China Sea","Ningbo Approach","Shanghai Approach"],
 ["Hong Kong Approach","Taiwan Strait"],
 ["East China Sea","Jeju S","Korea Strait"],
 ["Jeju S","Miyako Strait","Pacific W","Pacific NW","Pacific N","Pacific NE","Pacific E","LA Approach"],
 ["East China Sea","Miyako Strait"],
 ["Singapore Strait","Horsburgh","Natuna W","Karimata N","Karimata","Java Sea","Lombok N","Lombok S","Indian Ocean SE","Cape Leeuwin","Bight","Bass W","Port Phillip"],
 ["Bass W","Bass E","Tasman Coast","Sydney Approach"],
 ["Port Phillip","Bass E"],
]
HUBS = {
 "NLRTM":"North Sea South","BEANR":"Scheldt Mouth","DEHAM":"German Bight","SEGOT":"Kattegat","FIHEL":"Gulf of Finland","GBFXT":"Thames Approach",
 "ESVLC":"Valencia Approach","MAPTM":"Gibraltar","GRPIR":"Saronic","EGPSD":"Port Said Approach","SAJED":"Jeddah Approach","OMSLL":"Salalah Approach",
 "AEFJR":"Fujairah Approach","AEJEA":"Jebel Ali Approach","INMUN":"Gulf of Kutch","INNSA":"Mumbai Approach","INCOK":"Cochin Approach","LKCMB":"Colombo Approach",
 "INMAA":"Chennai Approach","INVTZ":"Vizag Approach","MYPKG":"Klang Approach","SGSIN":"Singapore Strait","HKHKG":"Hong Kong Approach","CNSHA":"Shanghai Approach",
 "CNNGB":"Ningbo Approach","KRPUS":"Korea Strait","USLAX":"LA Approach","USNYC":"New York Approach","USSAV":"Savannah Approach","USHOU":"Galveston Approach",
 "BRSSZ":"Santos Approach","ZADUR":"Durban Approach","AUMEL":"Port Phillip","AUSYD":"Sydney Approach",
}

EARTH_NM = 3440.065  # mean Earth radius in nautical miles


def gc_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_NM * math.asin(min(1.0, math.sqrt(a)))


def gc_point(lat1: float, lon1: float, lat2: float, lon2: float, f: float) -> tuple[float, float]:
    """Point a fraction f of the way along the great circle between two points."""
    la1, lo1, la2, lo2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = gc_nm(lat1, lon1, lat2, lon2) / EARTH_NM
    if d < 1e-9:
        return lat1, lon1
    a, b = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
    x = a * math.cos(la1) * math.cos(lo1) + b * math.cos(la2) * math.cos(lo2)
    y = a * math.cos(la1) * math.sin(lo1) + b * math.cos(la2) * math.sin(lo2)
    z = a * math.sin(la1) + b * math.sin(la2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


_ADJ: dict[str, dict[str, float]] | None = None
_CACHE: dict[tuple, list[tuple[float, float]]] = {}


def _adjacency() -> dict[str, dict[str, float]]:
    global _ADJ
    if _ADJ is None:
        adj: dict[str, dict[str, float]] = {n: {} for n in NODES}
        for chain in CHAINS:
            for a, b in zip(chain, chain[1:]):
                d = gc_nm(*NODES[a], *NODES[b])
                adj[a][b] = d
                adj[b][a] = d
        _ADJ = adj
    return _ADJ


def _shortest(src: str, dst: str) -> list[str]:
    adj = _adjacency()
    dist, prev, heap = {src: 0.0}, {}, [(0.0, src)]
    while heap:
        d, n = heapq.heappop(heap)
        if n == dst:
            break
        if d > dist.get(n, math.inf):
            continue
        for m, w in adj[n].items():
            nd = d + w
            if nd < dist.get(m, math.inf):
                dist[m], prev[m] = nd, n
                heapq.heappush(heap, (nd, m))
    if dst not in dist:
        return [src, dst]
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    return path[::-1]


def route_between(a: tuple[float, float, str | None], b: tuple[float, float, str | None]) -> list[tuple[float, float]]:
    """Polyline (lat, lon) from port A to port B along the sea-lane network. Each arg is (lat, lon, hub_node)."""
    key = (a, b)
    if key in _CACHE:
        return _CACHE[key]
    pts = [(a[0], a[1])]
    if a[2] in NODES and b[2] in NODES:
        pts += [NODES[n] for n in _shortest(a[2], b[2])]
    pts.append((b[0], b[1]))
    out = [pts[0]] + [p for prev, p in zip(pts, pts[1:]) if p != prev]
    _CACHE[key] = out
    return out


def polyline_nm(pts: list[tuple[float, float]]) -> float:
    return sum(gc_nm(*p, *q) for p, q in zip(pts, pts[1:]))


def point_along(pts: list[tuple[float, float]], nm: float) -> tuple[float, float, float]:
    """(lat, lon, heading) after sailing `nm` along the polyline (clamped to its ends)."""
    if len(pts) < 2:
        return pts[0][0], pts[0][1], 0.0
    left = max(nm, 0.0)
    for p, q in zip(pts, pts[1:]):
        seg = gc_nm(*p, *q)
        if left <= seg or (q is pts[-1]):
            f = 1.0 if seg == 0 else min(left / seg, 1.0)
            lat, lon = gc_point(*p, *q, f)
            return lat, lon, bearing(*p, *q)
        left -= seg
    return pts[-1][0], pts[-1][1], 0.0


NOTABLE = {
    "Suez": "Suez Canal", "Bab el Mandeb": "Bab-el-Mandeb", "Gibraltar": "Strait of Gibraltar", "Dover Strait": "Dover Strait",
    "Malacca C": "Strait of Malacca", "Hormuz": "Strait of Hormuz", "Cape Agulhas": "Cape of Good Hope", "Lombok N": "Lombok Strait",
    "Oresund N": "Øresund", "Singapore Strait": "Singapore Strait", "Korea Strait": "Korea Strait", "Florida Straits": "Straits of Florida",
    "Sicily Channel": "Sicily Channel", "Taiwan Strait": "Taiwan Strait", "Great Channel": "Great Channel",
}


def route_via(a_hub: str | None, b_hub: str | None) -> list[str]:
    """Names of notable straits/canals/capes a route between two hubs passes through."""
    if a_hub not in NODES or b_hub not in NODES:
        return []
    out: list[str] = []
    for n in _shortest(a_hub, b_hub):
        label = NOTABLE.get(n)
        if label and label not in out:
            out.append(label)
    return out


def nearest_node(lat: float, lon: float) -> str:
    return min(NODES, key=lambda n: gc_nm(lat, lon, *NODES[n]))
