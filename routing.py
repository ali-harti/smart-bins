# =============================================================
#  routing.py  -  The BRAIN of the platform.
#  1) turn a sensor distance into a fill level (%)
#  2) decide which poubelles must be collected
#  3) find the best route for the trucks (Google OR-Tools)
# =============================================================
import math

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

import config
import roads


# ---------- 1) sensor distance -> fill level ----------------------
def distance_to_fill(distance_cm):
    """Sensor says 25 cm -> the poubelle is 80 % full."""
    garbage_height = config.BIN_HEIGHT_CM - (distance_cm - config.SENSOR_OFFSET_CM)
    fill = garbage_height / config.BIN_HEIGHT_CM * 100
    return max(0.0, min(100.0, round(fill, 1)))


# ---------- 2) which poubelles to collect --------------------------
MIN_HOURS_FOR_RATE = 6
def estimate_rate(history):
    """How many % per hour this poubelle is filling.
    history = list of (hour, fill) since the last time it was emptied.
    We look at the last 24 hours only."""
    if len(history) < 2:
        return None
    last_hour = history[-1][0]
    recent = [(h, f) for h, f in history if h >= last_hour - 24]
    (h1, f1), (h2, f2) = recent[0], recent[-1]
    # less than 6 hours of data: the sensor noise is bigger than the
    # real change, so we don't guess a speed yet
    if h2 - h1 < MIN_HOURS_FOR_RATE:
        return None
    return max(0.0, (f2 - f1) / (h2 - h1))


def select_bins(bins, threshold=config.THRESHOLD, horizon=config.HORIZON_HOURS):
    """bins = list of dicts {id, lat, lon, fill, rate}
    A poubelle is chosen if:
      - it is already at the threshold (e.g. 70 %), OR
      - at its current speed it will be full before the next round."""
    chosen = []
    for b in bins:
        predicted = b["fill"] + (b.get("rate") or 0) * horizon
        if b["fill"] >= threshold:
            chosen.append({**b, "reason": "full"})
        elif predicted >= 100:
            chosen.append({**b, "reason": "will be full soon"})
    return chosen


# ---------- 4) gasoil, money, ideal number of trucks -----------------
# (these use plan_routes(), written just below)
def fuel_cost(km, price=config.FUEL_PRICE_MAD):
    """How many litres of gasoil and how many MAD for this distance."""
    litres = km * config.TRUCK["fuel_l_100km"] / 100
    return round(litres, 1), round(litres * price, 2)


def best_plan(stops, price=config.FUEL_PRICE_MAD, max_trucks=config.MAX_TRUCKS):
    """The full calculation in ONE step:
    1) how much garbage is waiting -> minimum trucks by capacity
    2) compute the ROUTE for a few numbers of trucks (e.g. 1, 2, 3)
    3) from each route's km -> gasoil -> cost in MAD
    4) ideal = the smallest number of trucks that collects everything
       (each extra truck adds a trip depot -> city -> depot,
        so more trucks never cost less gasoil)"""
    capacity = config.TRUCK["capacity_l"]
    garbage = sum(s["fill"] / 100 * config.BIN_VOLUME_L for s in stops)
    minimum = max(1, math.ceil(garbage / capacity))
    rows, plans = [], {}
    first = max(1, minimum - 1)               # also show one "too few" case
    last = min(max_trucks, minimum + 1)
    for n in range(first, last + 1):
        plan = plan_routes(stops, num_trucks=n, capacity_l=capacity, time_limit_s=1)
        litres, cost = fuel_cost(plan["total_km"], price)
        plans[n] = plan
        rows.append({"trucks": n, "used": len(plan["routes"]),
                     "km": plan["total_km"], "fuel_l": litres,
                     "cost_mad": cost, "skipped": len(plan["skipped"])})
    ok = [r for r in rows if r["skipped"] == 0]
    best = ok[0] if ok else rows[-1]          # not enough trucks: use the most
    return {"garbage_l": round(garbage), "capacity_l": capacity,
            "minimum_by_capacity": minimum, "rows": rows,
            "ideal": best["trucks"], "enough": bool(ok),
            "plan": plans[best["trucks"]]}


# ---------- 3) best route -----------------------------------------
def haversine_km(a, b):
    """Straight-line distance in km between two GPS points."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    d = (math.sin((lat2 - lat1) / 2) ** 2 +
         math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(d))


def build_path(points, use_roads):
    """The line drawn on the map: along the streets, or straight lines."""
    if not use_roads:
        return [list(p) for p in points]
    path = []
    for a, b in zip(points[:-1], points[1:]):
        path += roads.road_path(a, b)
    return path


def plan_routes(stops, num_trucks=config.NUM_TRUCKS,
                capacity_l=config.TRUCK_CAPACITY_L, time_limit_s=2):
    """Find the shortest routes so the trucks visit every stop.
    stops = list of dicts {id, lat, lon, fill}
    Returns the route of each truck, the km, and the skipped poubelles
    (if the trucks are too small to take everything)."""
    if not stops:
        return {"routes": [], "total_km": 0.0, "skipped": []}

    # point 0 = depot, then one point per poubelle
    points = [config.DEPOT] + [(s["lat"], s["lon"]) for s in stops]
    n = len(points)
    use_roads = roads.available()
    if use_roads:
        # real driving distances along the streets (one-way streets included)
        dist = roads.road_distances(points)                 # metres
    else:
        # no street map: straight line x 1.3
        dist = [[int(haversine_km(points[i], points[j]) * config.ROAD_FACTOR * 1000)
                 for j in range(n)] for i in range(n)]      # metres
    demand = [0] + [int(s["fill"] / 100 * config.BIN_VOLUME_L) for s in stops]

    manager = pywrapcp.RoutingIndexManager(n, num_trucks, 0)
    model = pywrapcp.RoutingModel(manager)

    # cost of going from one point to another = the distance
    def distance_cb(i, j):
        return dist[manager.IndexToNode(i)][manager.IndexToNode(j)]
    dist_index = model.RegisterTransitCallback(distance_cb)
    model.SetArcCostEvaluatorOfAllVehicles(dist_index)

    # each truck cannot carry more than its capacity
    def demand_cb(i):
        return demand[manager.IndexToNode(i)]
    dem_index = model.RegisterUnaryTransitCallback(demand_cb)
    model.AddDimensionWithVehicleCapacity(
        dem_index, 0, [capacity_l] * num_trucks, True, "Load")

    # a poubelle may be skipped only if really needed (big penalty,
    # bigger for fuller poubelles so they are kept first)
    for node in range(1, n):
        penalty = 100_000 + int(stops[node - 1]["fill"] * 10_000)
        model.AddDisjunction([manager.NodeToIndex(node)], penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC)
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH)
    params.time_limit.FromSeconds(time_limit_s)

    solution = model.SolveWithParameters(params)
    if solution is None:
        return {"routes": [], "total_km": 0.0, "skipped": [s["id"] for s in stops]}

    routes, visited = [], set()
    for truck in range(num_trucks):
        index = model.Start(truck)
        ids, order, metres, load = [], [0], 0, 0
        while not model.IsEnd(index):
            nxt = solution.Value(model.NextVar(index))
            metres += dist[manager.IndexToNode(index)][manager.IndexToNode(nxt)]
            node = manager.IndexToNode(nxt)
            order.append(node)                       # 0 at the end = depot
            if node != 0:
                stop = stops[node - 1]
                ids.append(stop["id"])
                load += demand[node]
                visited.add(stop["id"])
            index = nxt
        if ids:
            path = build_path([points[i] for i in order], use_roads)
            routes.append({"truck": truck + 1, "stops": ids, "path": path,
                           "stop_points": [list(points[i]) for i in order[1:-1]],
                           "km": round(metres / 1000, 2), "load_l": load})

    skipped = [s["id"] for s in stops if s["id"] not in visited]
    total = round(sum(r["km"] for r in routes), 2)
    return {"routes": routes, "total_km": total, "skipped": skipped}
