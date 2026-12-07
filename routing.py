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


def select_bins(bins, threshold=config.THRESHOLD, horizon=config.HORIZON_HOURS,
                current_hour=0, profiles=None):
    """bins = list of dicts {id, lat, lon, fill, rate}
    A poubelle is chosen if:
      - it is already at the threshold (e.g. 70 %), OR
      - predicted fill over the next `horizon` hours reaches 100 %
        (combining recent slope with learned SQLite weekly/hourly profile)."""
    chosen = []
    for b in bins:
        recent_rate = b.get("rate")
        prof = profiles.get(b["id"]) if profiles else None
        if prof:
            mean_p = sum(prof.values()) / len(prof)
            hist_gain = 0.0
            for dh in range(1, horizon + 1):
                how = (int(current_hour) + dh) % 168
                if how in prof:
                    hist_gain += prof[how]
                else:
                    # fallback to same hour of day across learned days
                    hod = how % 24
                    same_hod = [v for k, v in prof.items() if k % 24 == hod]
                    hist_gain += (sum(same_hod) / len(same_hod)) if same_hod else mean_p
            if recent_rate is not None:
                gain = 0.5 * (recent_rate * horizon) + 0.5 * hist_gain
            else:
                gain = hist_gain
        else:
            gain = (recent_rate or 0) * horizon
        predicted = b["fill"] + gain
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


def best_plan(stops, price=config.FUEL_PRICE_MAD, max_trucks=config.MAX_TRUCKS,
              depots=None, landfill=None, hour=0):
    """The full calculation in ONE step:
    1) how much garbage is waiting -> minimum trucks by capacity
    2) compute the ROUTE (time-optimal with traffic + shift limit) for candidate truck counts
    3) from each route's km -> gasoil -> cost in MAD
    4) ideal = the lowest-km valid plan (evaluating across depots if multi-depot)"""
    depot_list = [tuple(d) for d in depots] if depots else [config.DEPOT]
    d_count = len(depot_list)
    capacity = config.TRUCK["capacity_l"]
    garbage = sum(s["fill"] / 100 * config.BIN_VOLUME_L for s in stops)
    minimum = max(1, math.ceil(garbage / capacity))
    rows, plans = [], {}
    first = max(1, minimum - 1)               # also show one "too few" case
    last = min(max_trucks, max(minimum + 2, d_count))
    for n in range(first, last + 1):
        plan = plan_routes(stops, num_trucks=n, capacity_l=capacity,
                           time_limit_s=1, include_paths=False,
                           depots=depot_list, landfill=landfill, hour=hour)
        litres, cost = fuel_cost(plan["total_km"], price)
        plans[n] = plan
        rows.append({"trucks": n, "used": len(plan["routes"]),
                     "km": plan["total_km"], "fuel_l": litres,
                     "cost_mad": cost, "skipped": len(plan["skipped"]),
                     "duration_min": plan.get("max_duration_min", 0)})
    ok = [r for r in rows if r["skipped"] == 0]
    best = min(ok, key=lambda r: (r["km"], r["trucks"])) if ok else rows[-1]
    best_plan_full = plans[best["trucks"]]
    use_roads = roads.available()
    lf_pt = tuple(landfill) if landfill else None
    for r in best_plan_full["routes"]:
        d_pt = depot_list[r.get("depot_index", 0)]
        pts = [d_pt] + [tuple(p) for p in r["stop_points"]]
        if lf_pt is not None:
            pts.append(lf_pt)
        pts.append(d_pt)
        r["path"] = build_path(pts, use_roads)
    return {"garbage_l": round(garbage), "capacity_l": capacity,
            "minimum_by_capacity": minimum, "rows": rows,
            "ideal": best["trucks"], "enough": bool(ok),
            "plan": best_plan_full}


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
                capacity_l=config.TRUCK_CAPACITY_L, time_limit_s=2,
                include_paths=True, depots=None, landfill=None, hour=0,
                max_shift_s=config.MAX_SHIFT_SECONDS):
    """Find travel-time-optimal routes (respecting traffic, truck capacity,
    shift duration, and optional Mediouna landfill leg: Depot -> Stops -> Landfill -> Depot)."""
    if not stops:
        return {"routes": [], "total_km": 0.0, "skipped": [],
                "traffic_factor": roads.traffic_factor(hour), "max_duration_min": 0}

    depot_list = [tuple(d) for d in depots] if depots else [config.DEPOT]
    d_count = len(depot_list)
    if landfill is not None:
        landfill_idx = d_count
        stop_offset = d_count + 1
        points = depot_list + [tuple(landfill)] + [(s["lat"], s["lon"]) for s in stops]
    else:
        landfill_idx = None
        stop_offset = d_count
        points = depot_list + [(s["lat"], s["lon"]) for s in stops]
    n = len(points)
    use_roads = roads.available()
    tf = roads.traffic_factor(hour)
    if use_roads:
        dist, tmat = roads.road_matrices(points, hour=hour)
    else:
        dist = [[int(haversine_km(points[i], points[j]) * config.ROAD_FACTOR * 1000)
                 for j in range(n)] for i in range(n)]
        tmat = [[max(1, int(round(dist[i][j] / (25.0 / 3.6) * tf))) if i != j else 0
                 for j in range(n)] for i in range(n)]

    demand = [0] * stop_offset + [int(s["fill"] / 100 * config.BIN_VOLUME_L) for s in stops]
    starts = [t % d_count for t in range(num_trucks)]
    ends = [landfill_idx] * num_trucks if landfill_idx is not None else starts

    manager = pywrapcp.RoutingIndexManager(n, num_trucks, starts, ends)
    model = pywrapcp.RoutingModel(manager)

    # Primary objective: minimize driving + service time (under Casablanca traffic)
    def time_cb(i, j):
        ni, nj = manager.IndexToNode(i), manager.IndexToNode(j)
        if landfill_idx is not None and ni < d_count and nj == landfill_idx:
            return 0
        service = config.BIN_SERVICE_SECONDS if ni >= stop_offset else 0
        return tmat[ni][nj] + service
    time_index = model.RegisterTransitCallback(time_cb)
    model.SetArcCostEvaluatorOfAllVehicles(time_index)

    # Shift duration constraint (reserving Mediouna unloading + return-to-depot time)
    if landfill_idx is not None:
        vehicle_shift_caps = [
            max(1800, max_shift_s - config.LANDFILL_DUMP_SECONDS - tmat[landfill_idx][starts[t]])
            for t in range(num_trucks)
        ]
    else:
        vehicle_shift_caps = [max_shift_s] * num_trucks
    model.AddDimensionWithVehicleCapacity(
        time_index, 0, vehicle_shift_caps, True, "Time")

    # Truck load capacity constraint
    def demand_cb(i):
        return demand[manager.IndexToNode(i)]
    dem_index = model.RegisterUnaryTransitCallback(demand_cb)
    model.AddDimensionWithVehicleCapacity(
        dem_index, 0, [capacity_l] * num_trucks, True, "Load")

    # Allow skipping a bin only if capacity or shift time is insufficient
    for node in range(stop_offset, n):
        penalty = 200_000 + int(stops[node - stop_offset]["fill"] * 10_000)
        model.AddDisjunction([manager.NodeToIndex(node)], penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC)
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH)
    params.time_limit.FromSeconds(time_limit_s)

    solution = model.SolveWithParameters(params)
    if solution is None:
        return {"routes": [], "total_km": 0.0, "skipped": [s["id"] for s in stops],
                "traffic_factor": tf, "max_duration_min": 0}

    routes, visited = [], set()
    for truck in range(num_trucks):
        depot_idx = starts[truck]
        index = model.Start(truck)
        ids, order, metres, drive_s, load = [], [depot_idx], 0, 0, 0
        while not model.IsEnd(index):
            nxt = solution.Value(model.NextVar(index))
            ni, nj = manager.IndexToNode(index), manager.IndexToNode(nxt)
            if not (landfill_idx is not None and ni < d_count and nj == landfill_idx):
                metres += dist[ni][nj]
                drive_s += tmat[ni][nj]
            order.append(nj)
            if nj >= stop_offset:
                stop = stops[nj - stop_offset]
                ids.append(stop["id"])
                load += demand[nj]
                visited.add(stop["id"])
            index = nxt
        if ids:
            if landfill_idx is not None:
                metres += dist[landfill_idx][depot_idx]
                drive_s += tmat[landfill_idx][depot_idx]
                order.append(depot_idx)
                stop_slice = order[1:-2]
                total_time_s = drive_s + len(ids) * config.BIN_SERVICE_SECONDS + config.LANDFILL_DUMP_SECONDS
            else:
                stop_slice = order[1:-1]
                total_time_s = drive_s + len(ids) * config.BIN_SERVICE_SECONDS
            path = build_path([points[i] for i in order], use_roads) if include_paths else []
            routes.append({"truck": truck + 1, "depot_index": depot_idx,
                           "stops": ids, "path": path,
                           "stop_points": [list(points[i]) for i in stop_slice],
                           "km": round(metres / 1000, 2),
                           "duration_min": round(total_time_s / 60, 1),
                           "load_l": load})

    skipped = [s["id"] for s in stops if s["id"] not in visited]
    total = round(sum(r["km"] for r in routes), 2)
    max_dur = max((r["duration_min"] for r in routes), default=0)
    return {"routes": routes, "total_km": total, "skipped": skipped,
            "traffic_factor": tf, "max_duration_min": max_dur}
