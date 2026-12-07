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
import math
import os
import random

import networkx as nx

import config

MAP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "roads_casablanca.graphml")
MARGIN = 0.006          # download a bit more than the zone (~600 m)

_graph = None           # the street map (loaded once)
_nodes = None           # list of (node_id, lat, lon) for searching
_cache = {}             # node -> distances to all other nodes


def load_graph(verbose=True):
    """Load the street map (download it the first time).
    Returns None if it is not possible (no internet the first time):
    then the project falls back to straight lines."""
    global _graph, _nodes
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
    _nodes = [(n, d["y"], d["x"]) for n, d in g.nodes(data=True)]
    if verbose:
        print(f"[roads] Street map ready: {len(g.nodes)} crossings, {len(g.edges)} street parts")
    return g


def available():
    return load_graph(verbose=False) is not None


def _dist_m(lat1, lon1, lat2, lon2):
    """Quick distance in metres (good enough for small distances)."""
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return 6371000 * math.hypot(x, y)


def nearest_node(lat, lon):
    """The street crossing closest to a GPS point."""
    return min(_nodes, key=lambda n: _dist_m(lat, lon, n[1], n[2]))[0]


def _lengths_from(node):
    """Driving distance from one crossing to every other one (Dijkstra)."""
    if node not in _cache:
        _cache[node] = nx.single_source_dijkstra_path_length(_graph, node, weight="length")
    return _cache[node]


def road_distances(points):
    """Matrix of real driving distances in metres.
    points = list of (lat, lon). dist[i][j] = from i to j."""
    nodes = [nearest_node(lat, lon) for lat, lon in points]
    n = len(points)
    dist = [[0] * n for _ in range(n)]
    for i in range(n):
        lengths = _lengths_from(nodes[i])
        for j in range(n):
            if i != j:
                # (if a point cannot be reached, use a very long distance)
                dist[i][j] = int(lengths.get(nodes[j], 10**7))
    return dist


def road_path(a, b):
    """GPS points along the streets to drive from point a to point b."""
    u, v = nearest_node(*a), nearest_node(*b)
    coords = [list(a)]
    if u != v:
        nodes = nx.shortest_path(_graph, u, v, weight="length")
        for x, y in zip(nodes[:-1], nodes[1:]):
            # if several streets join x and y, take the shortest one
            data = min(_graph.get_edge_data(x, y).values(), key=lambda d: d.get("length", 0))
            if "geometry" in data:                     # curved street
                coords += [[lat, lon] for lon, lat in data["geometry"].coords]
            else:                                      # straight street
                coords += [[_graph.nodes[x]["y"], _graph.nodes[x]["x"]],
                           [_graph.nodes[y]["y"], _graph.nodes[y]["x"]]]
    coords.append(list(b))
    return coords


def street_points(n, seed=config.RANDOM_SEED):
    """n random street corners inside the zone
    (so the fake poubelles are on the street, not inside buildings)."""
    rng = random.Random(seed)
    candidates = sorted(
        (round(d["y"], 6), round(d["x"], 6)) for _, d in _graph.nodes(data=True)
        if config.AREA_LAT_MIN <= d["y"] <= config.AREA_LAT_MAX
        and config.AREA_LON_MIN <= d["x"] <= config.AREA_LON_MAX)
    return rng.sample(candidates, min(n, len(candidates)))


if __name__ == "__main__":
    g = load_graph()
    if g is not None:
        print("OK - the platform will now follow the real streets.")
