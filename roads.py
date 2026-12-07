# =============================================================
#  roads.py  -  The REAL STREETS of Casablanca (like a GPS).
#  Downloads the street map of the zone from OpenStreetMap ONE time,
#  saves it in "roads_casablanca.graphml", then works offline.
#
#  Run it once before the rest (needs internet, ~30 seconds):
#      python roads.py
#
#  Gives the rest of the project:
#   - road_distances(points)  : real driving distance (metres) between
#                               every pair of points (one-way streets included)
#   - road_path(a, b)         : the list of GPS points along the streets
#   - street_points(n, seed)  : n random street corners (for the bins)
# =============================================================
import heapq
import json
import math
import os
import random
import threading

import networkx as nx
import numpy as np

import config

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MAP_FILE = os.path.join(BASE_DIR, "roads_casablanca.graphml")
ARRONDISSEMENTS_PATH = os.path.join(BASE_DIR, config.ARRONDISSEMENTS_FILE)
POIS_PATH = os.path.join(BASE_DIR, config.POIS_FILE)
MARGIN = 0.006          # download a bit more than the zone (~600 m)

_graph = None           # the street map (loaded once)
_node_idx = None        # node_id -> 0..V-1
_adj = None             # flat adjacency list: _adj[u] = [(v, length_m, time_s, cost_s), ...]
_truck_nodes = None     # set of node IDs accessible on non-narrow streets
_node_ids = None        # numpy array of node IDs
_node_lats = None       # numpy array of node latitudes
_node_lons = None       # numpy array of node longitudes
_cache = {}             # node_idx -> (dist_list_m, time_list_s)
_cache_lock = threading.Lock()
_arrondissements_gj = None
_pois_data = None

_HIGHWAY_SPEED_KMH = {
    "motorway": 55, "motorway_link": 35,
    "trunk": 55, "trunk_link": 35,
    "primary": 45, "primary_link": 30,
    "secondary": 35, "secondary_link": 25,
    "tertiary": 28, "tertiary_link": 22,
    "unclassified": 22, "residential": 22,
    "living_street": 10, "busway": 30,
}


def _first_val(v):
    return v[0] if isinstance(v, list) and v else v


def _parse_float(val):
    val = _first_val(val)
    if val is None:
        return None
    s = "".join(ch for ch in str(val) if ch.isdigit() or ch == ".")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def _is_narrow_edge(d):
    hw = str(_first_val(d.get("highway", "")) or "")
    if hw == "living_street" or str(_first_val(d.get("narrow", "")) or "") == "yes":
        return True
    w = _parse_float(d.get("width"))
    if w is not None and w < config.MIN_TRUCK_WIDTH_M:
        return True
    return False


def _edge_metrics(d):
    """Return (length_m, time_s, truck_cost_s, is_narrow) for an OSM edge."""
    length_m = max(1, int(round(float(d.get("length", 1.0)))))
    hw = str(_first_val(d.get("highway", "residential")) or "residential")
    base_kmh = _HIGHWAY_SPEED_KMH.get(hw, 22)
    maxspd = _parse_float(d.get("maxspeed"))
    if maxspd and 5 <= maxspd <= 120:
        speed_kmh = min(55.0, maxspd)
    else:
        speed_kmh = float(base_kmh)
    time_s = max(1, int(round(length_m / (speed_kmh / 3.6))))
    narrow = _is_narrow_edge(d)
    cost_s = time_s * (5 if narrow else 1)
    return length_m, time_s, cost_s, narrow


def traffic_factor(hour):
    """Casablanca time-of-day congestion multiplier."""
    h = int(hour) % 24
    if 7 <= h <= 9:
        return 1.55
    if 12 <= h <= 14:
        return 1.35
    if 17 <= h <= 20:
        return 1.65
    if 10 <= h <= 16:
        return 1.25
    if h in (6, 21):
        return 1.15
    return 1.0


def load_graph(verbose=True):
    """Load the street map (download it the first time).
    Returns None if it is not possible (no internet the first time):
    then the project falls back to straight lines."""
    global _graph, _node_idx, _adj, _truck_nodes, _node_ids, _node_lats, _node_lons
    if _graph is not None:
        return _graph
    try:
        import osmnx as ox
        if os.path.exists(MAP_FILE):
            g = ox.load_graphml(MAP_FILE)
        else:
            if verbose:
                print("Downloading the streets of Casablanca from OpenStreetMap...")
            bbox = (config.AREA_LON_MIN - MARGIN, config.AREA_LAT_MIN - MARGIN,
                    config.AREA_LON_MAX + MARGIN, config.AREA_LAT_MAX + MARGIN)
            g = ox.graph_from_bbox(bbox, network_type="drive")
            # keep only streets where you can go AND come back
            g = ox.truncate.largest_component(g, strongly=True)
            ox.save_graphml(g, MAP_FILE)
            if verbose:
                print(f"Saved {MAP_FILE}")
    except Exception as e:                     # no internet, osmnx missing...
        if verbose:
            print(f"[roads] Street map not available ({e}). Using straight lines.")
        return None
    _graph = g
    nodes_data = list(g.nodes(data=True))
    _node_idx = {n: i for i, (n, _) in enumerate(nodes_data)}
    best_edge = {}
    truck_nodes = set()
    for u, v, d in g.edges(data=True):
        ui, vi = _node_idx[u], _node_idx[v]
        length_m, time_s, cost_s, narrow = _edge_metrics(d)
        d["truck_cost_s"] = cost_s
        if not narrow:
            truck_nodes.add(u)
            truck_nodes.add(v)
        key = (ui, vi)
        if key not in best_edge or cost_s < best_edge[key][2]:
            best_edge[key] = (length_m, time_s, cost_s)
    adj = [[] for _ in range(len(nodes_data))]
    for (ui, vi), (length_m, time_s, cost_s) in best_edge.items():
        adj[ui].append((vi, length_m, time_s, cost_s))
    _adj = adj
    _truck_nodes = truck_nodes
    _node_ids = np.array([n for n, _ in nodes_data], dtype=np.int64)
    _node_lats = np.array([d["y"] for _, d in nodes_data], dtype=np.float64)
    _node_lons = np.array([d["x"] for _, d in nodes_data], dtype=np.float64)
    if verbose:
        print(f"[roads] Street map ready: {len(g.nodes)} crossings, {len(g.edges)} street parts")
    return g


def available():
    return load_graph(verbose=False) is not None


def nearest_node(lat, lon):
    """The street crossing closest to a GPS point."""
    cos_lat = math.cos(math.radians(lat))
    dx = (_node_lons - lon) * cos_lat
    dy = _node_lats - lat
    idx = int(np.argmin(dx * dx + dy * dy))
    return int(_node_ids[idx])


def _lengths_from(node):
    """Shortest truck-accessible path from one crossing to every other one.
    Returns (dist_list_m, time_list_s) minimizing truck_cost_s."""
    src = _node_idx[node]
    with _cache_lock:
        cached = _cache.get(src)
    if cached is not None:
        return cached
    n_nodes = len(_adj)
    best_c = [10**9] * n_nodes
    dist = [10**7] * n_nodes
    rtime = [10**6] * n_nodes
    best_c[src] = 0
    dist[src] = 0
    rtime[src] = 0
    pq = [(0, src)]
    adj = _adj
    while pq:
        c, u = heapq.heappop(pq)
        if c > best_c[u]:
            continue
        du, tu = dist[u], rtime[u]
        for v, lm, ts, cs in adj[u]:
            nc = c + cs
            if nc < best_c[v]:
                best_c[v] = nc
                dist[v] = du + lm
                rtime[v] = tu + ts
                heapq.heappush(pq, (nc, v))
    res = (dist, rtime)
    with _cache_lock:
        _cache[src] = res
    return res


def road_matrices(points, hour=0):
    """Matrices of real driving distance (metres) and travel time (seconds)
    for `points = [(lat, lon), ...]` at simulation hour `hour`."""
    nodes = [nearest_node(lat, lon) for lat, lon in points]
    idxs = [_node_idx[nd] for nd in nodes]
    tf = traffic_factor(hour)
    n = len(points)
    dist = [[0] * n for _ in range(n)]
    tmat = [[0] * n for _ in range(n)]
    for i in range(n):
        d_list, t_list = _lengths_from(nodes[i])
        d_row, t_row = dist[i], tmat[i]
        for j in range(n):
            if i != j:
                d_row[j] = d_list[idxs[j]]
                t_row[j] = max(1, int(round(t_list[idxs[j]] * tf)))
    return dist, tmat


def road_distances(points):
    """Matrix of real driving distances in metres."""
    dist, _ = road_matrices(points, hour=0)
    return dist


def road_path(a, b):
    """GPS points along truck-accessible streets to drive from a to b."""
    u, v = nearest_node(*a), nearest_node(*b)
    coords = [list(a)]
    if u != v:
        nodes = nx.shortest_path(_graph, u, v, weight="truck_cost_s")
        for x, y in zip(nodes[:-1], nodes[1:]):
            data = min(_graph.get_edge_data(x, y).values(),
                       key=lambda d: d.get("truck_cost_s", d.get("length", 0)))
            if "geometry" in data:                     # curved street
                coords += [[lat, lon] for lon, lat in data["geometry"].coords]
            else:                                      # straight street
                coords += [[_graph.nodes[x]["y"], _graph.nodes[x]["x"]],
                           [_graph.nodes[y]["y"], _graph.nodes[y]["x"]]]
    coords.append(list(b))
    return coords


def warm_point(lat, lon):
    """Precompute shortest paths from the nearest street node (for background warming)."""
    if _adj is not None:
        _lengths_from(nearest_node(lat, lon))


def load_pois():
    """Load real Casablanca OSM POIs (markets + commercial points)."""
    global _pois_data
    if _pois_data is None and os.path.exists(POIS_PATH):
        with open(POIS_PATH, "r", encoding="utf-8") as f:
            _pois_data = json.load(f)
    return _pois_data


def load_arrondissements():
    """Load the 16 Casablanca arrondissements GeoJSON + RGPH 2024 data."""
    global _arrondissements_gj
    if _arrondissements_gj is None and os.path.exists(ARRONDISSEMENTS_PATH):
        with open(ARRONDISSEMENTS_PATH, "r", encoding="utf-8") as f:
            _arrondissements_gj = json.load(f)
    return _arrondissements_gj


def _spread_in_nodes(node_coords, count, rng):
    """Pick `count` evenly distributed coordinates from `node_coords` using a sub-grid."""
    if count <= 0 or not node_coords:
        return []
    if len(node_coords) <= count:
        out = list(node_coords)
        rng.shuffle(out)
        return out
    lats = [p[0] for p in node_coords]
    lons = [p[1] for p in node_coords]
    lat_min, lat_max = min(lats), max(lats)
    lon_min, lon_max = min(lons), max(lons)
    grid_n = max(2, int(math.ceil(math.sqrt(count))))
    lat_span = max(1e-6, (lat_max - lat_min) / grid_n)
    lon_span = max(1e-6, (lon_max - lon_min) / grid_n)
    cells = {}
    for lat, lon in node_coords:
        r = min(grid_n - 1, int((lat - lat_min) / lat_span))
        c = min(grid_n - 1, int((lon - lon_min) / lon_span))
        cells.setdefault((r, c), []).append((lat, lon))
    buckets = [sorted(v) for _, v in sorted(cells.items())]
    for b in buckets:
        rng.shuffle(b)
    chosen = []
    while len(chosen) < count and buckets:
        rng.shuffle(buckets)
        nxt = []
        for b in buckets:
            if b and len(chosen) < count:
                chosen.append(b.pop())
            if b:
                nxt.append(b)
        buckets = nxt
    return chosen


def street_points_by_arrondissement(n, seed=config.RANDOM_SEED):
    """Place `n` bins on real streets across all 16 Casablanca arrondissements,
    proportional to official RGPH 2024 (HCP) population.
    Returns list of (lat, lon, arr_props_dict)."""
    gj = load_arrondissements()
    if not gj or not gj.get("features"):
        return [(lat, lon, None) for lat, lon in street_points(n, seed)]

    from shapely.geometry import Point, shape
    from shapely.prepared import prep

    rng = random.Random(seed)
    features = gj["features"]
    total_pop = sum(f["properties"]["population_2024"] for f in features)

    # Hamilton (largest-remainder) allocation so sum(quotas) == n
    exact = [n * f["properties"]["population_2024"] / total_pop for f in features]
    quotas = [int(math.floor(x)) for x in exact]
    rem = n - sum(quotas)
    order = sorted(range(len(features)), key=lambda i: exact[i] - quotas[i], reverse=True)
    for i in order[:rem]:
        quotas[i] += 1

    all_nodes = [(round(d["y"], 6), round(d["x"], 6))
                 for nid, d in _graph.nodes(data=True)
                 if not _truck_nodes or nid in _truck_nodes]
    placed = []
    for feat, quota in zip(features, quotas):
        props = feat["properties"]
        pg = prep(shape(feat["geometry"]))
        inside = [p for p in all_nodes if pg.contains(Point(p[1], p[0]))]
        picked = _spread_in_nodes(inside, quota, rng)
        for lat, lon in picked:
            placed.append((lat, lon, props))
    return placed


def street_points(n, seed=config.RANDOM_SEED):
    """n random street corners across all regions of Casablanca, weighted by
    urban street density (sqrt) so dense districts get more bins while every
    region stays well covered."""
    rng = random.Random(seed)
    rows, cols = 6, 8
    lat_span = (config.AREA_LAT_MAX - config.AREA_LAT_MIN) / rows
    lon_span = (config.AREA_LON_MAX - config.AREA_LON_MIN) / cols
    cells = {}
    for _, d in _graph.nodes(data=True):
        lat, lon = d["y"], d["x"]
        if (config.AREA_LAT_MIN <= lat <= config.AREA_LAT_MAX
                and config.AREA_LON_MIN <= lon <= config.AREA_LON_MAX):
            r = min(rows - 1, int((lat - config.AREA_LAT_MIN) / lat_span))
            c = min(cols - 1, int((lon - config.AREA_LON_MIN) / lon_span))
            cells.setdefault((r, c), []).append((round(lat, 6), round(lon, 6)))

    buckets = [sorted(v) for _, v in sorted(cells.items())]
    for b in buckets:
        rng.shuffle(b)

    weights = [math.sqrt(len(b)) for b in buckets]
    total_w = sum(weights) or 1.0
    quotas = [max(1, int(round(n * w / total_w))) for w in weights]

    selected = []
    # First pass: take each region's density-weighted share
    for b, q in zip(buckets, quotas):
        take = min(q, len(b), n - len(selected))
        if take > 0:
            selected.extend(b[-take:])
            del b[-take:]
        if len(selected) >= n:
            break

    # Adjust if rounding left us slightly short or long
    if len(selected) > n:
        rng.shuffle(selected)
        selected = selected[:n]
    while len(selected) < n and any(buckets):
        for b in buckets:
            if b and len(selected) < n:
                selected.append(b.pop())
    return selected


if __name__ == "__main__":
    g = load_graph()
    if g is not None:
        print("OK - the platform will now follow the real streets.")
