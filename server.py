# =============================================================
#  server.py  -  The PLATFORM.
#  - receives the messages of the sensors (fake now, real later)
#  - keeps the level of every poubelle
#  - computes the best route when you click the button
#  - shows everything on a map at http://127.0.0.1:5000
#
#  Run it with:   python server.py
# =============================================================
import math
import queue
import threading

from flask import Flask, jsonify, render_template, request

import config
import db
import roads
import routing

app = Flask(__name__)
lock = threading.Lock()

last_plan = None     # the last route computed
to_empty = []        # poubelles the truck has emptied (sent to the simulator)
state, control, bins, _profiles, _ = db.load_state()
auto_paused = {"on": False}   # the clock was paused by "Calculer le trajet"

_warm_queue = queue.Queue()
_warmed_coords = set()


def _warm_worker():
    """Quietly precompute street distances as bin locations arrive."""
    while True:
        lat, lon = _warm_queue.get()
        try:
            roads.warm_point(lat, lon)
        except Exception:
            pass
        _warm_queue.task_done()


threading.Thread(target=_warm_worker, daemon=True).start()


def bin_status(b):
    """Colour on the map: offline / full / soon / ok."""
    if state["hour"] - b["hour"] > config.OFFLINE_AFTER_HOURS:
        return "offline"
    if b["fill"] >= config.THRESHOLD:
        return "full"
    if b["fill"] + (b["rate"] or 0) * config.HORIZON_HOURS >= 100:
        return "soon"
    return "ok"


# ---------- 1) a sensor sends a message ----------------------------
# A REAL ESP32 will later send exactly the same JSON to this address:
#   POST /api/reading
#   {"bin_id": 12, "lat": 33.58, "lon": -7.62, "distance_cm": 25.0, "hour": 30}
def _record_reading(data, stat_deltas, reading_rows, updated_bins, batch_mode=False):
    """Store one sensor reading and update SQLite history buffers (caller holds lock)."""
    if data.get("generation", control["generation"]) != control["generation"]:
        return None
    fill = routing.distance_to_fill(float(data["distance_cm"]))
    hour = float(data["hour"])
    if batch_mode:
        state["hour"] = hour
    else:
        state["hour"] = max(state["hour"], hour)
    bid = data["bin_id"]
    b = bins.setdefault(bid, {
        "id": bid, "history": [], "rate": None})
    prev_entry = b["history"][-1] if b["history"] else None
    # if the level dropped, the poubelle was emptied:
    # start a new history
    if b["history"] and fill < b["history"][-1][1] - 10:
        b["history"] = []
    elif prev_entry is not None and hour > prev_entry[0]:
        dh = hour - prev_entry[0]
        df = max(0.0, fill - prev_entry[1])
        if dh <= 6:
            how = int(hour) % 168
            rate_h = df / dh
            stat_deltas.append((bid, how, rate_h))
            p = _profiles.setdefault(bid, {})
            # running approximation in memory (exact sum/cnt in SQLite)
            p[how] = rate_h if how not in p else (0.8 * p[how] + 0.2 * rate_h)

    b["history"].append((hour, fill))
    b["history"] = b["history"][-48:]      # keep the last 48 readings
    lat, lon = float(data["lat"]), float(data["lon"])
    b.update(lat=lat, lon=lon,
             fill=fill, hour=hour, distance_cm=float(data["distance_cm"]),
             rate=routing.estimate_rate(b["history"]),
             arrondissement=data.get("arrondissement", b.get("arrondissement", "")),
             prefecture=data.get("prefecture", b.get("prefecture", "")),
             zone=data.get("zone", b.get("zone", "")),
             poi_label=data.get("poi_label", b.get("poi_label", "")))
    reading_rows.append((bid, hour, int(hour) % 168, fill))
    updated_bins.append(b)
    coord = (round(lat, 5), round(lon, 5))
    if coord not in _warmed_coords:
        _warmed_coords.add(coord)
        _warm_queue.put((lat, lon))
    return fill


@app.post("/api/reading")
def receive_reading():
    data = request.get_json(force=True)
    stat_deltas, reading_rows, updated_bins = [], [], []
    with lock:
        fill = _record_reading(data, stat_deltas, reading_rows, updated_bins)
        if fill is None:
            return jsonify(ok=False, message="old message ignored (city was reset)")
        state_snap = dict(state)
        ctrl_snap = dict(control)
    db.save_batch(state_snap, ctrl_snap, updated_bins, reading_rows, stat_deltas)
    return jsonify(ok=True, fill=fill)


@app.post("/api/readings")
def receive_readings():
    """Batch endpoint used by simulator.py for fast city-scale updates."""
    items = request.get_json(force=True)
    accepted = 0
    stat_deltas, reading_rows, updated_bins = [], [], []
    with lock:
        for item in items:
            if _record_reading(item, stat_deltas, reading_rows, updated_bins, batch_mode=True) is not None:
                accepted += 1
        state_snap = dict(state)
        ctrl_snap = dict(control)
    if accepted:
        db.save_batch(state_snap, ctrl_snap, updated_bins, reading_rows, stat_deltas)
    return jsonify(ok=True, accepted=accepted)


# ---------- 2) the map asks for all poubelles ----------------------
@app.get("/api/bins")
def list_bins():
    with lock:
        out = [{"id": b["id"], "lat": b["lat"], "lon": b["lon"],
                "fill": b["fill"], "status": bin_status(b),
                "arrondissement": b.get("arrondissement", ""),
                "prefecture": b.get("prefecture", ""),
                "zone": b.get("zone", ""),
                "poi_label": b.get("poi_label", ""),
                "rate_per_day": round((b["rate"] or 0) * 24, 1)}
               for b in bins.values()]
        return jsonify(hour=state["hour"], depot=config.DEPOT,
                       depots=config.DEPOTS, landfill=config.LANDFILL,
                       traffic_factor=roads.traffic_factor(state["hour"]),
                       threshold=config.THRESHOLD, paused=control["paused"],
                       generation=control["generation"], bins=out)


# ---------- 3) compute the best route + ideal number of trucks -----
def read_options():
    """Read UI options: trucks, depot(s), delegated lot, Mediouna landfill, fuel price."""
    data = request.get_json(silent=True) or {}
    trucks = data.get("num_trucks", "auto")
    if trucks != "auto":
        trucks = max(1, min(config.MAX_TRUCKS, int(trucks)))
    price = float(data.get("fuel_price", config.FUEL_PRICE_MAD))
    lot_id = data.get("lot", "all")
    lot_obj = next((lt for lt in config.LOTS if lt["id"] == lot_id), None)

    depot_id = data.get("depot", "all")
    if depot_id == "all":
        if lot_obj:
            allowed = set(lot_obj["depots"])
            selected_depots = [d for d in config.DEPOTS if d["id"] in allowed] or config.DEPOTS
        else:
            selected_depots = config.DEPOTS
    else:
        match = next((d for d in config.DEPOTS if d["id"] == depot_id), config.DEPOTS[0])
        selected_depots = [match]
    include_landfill = bool(data.get("include_landfill", True))
    return trucks, price, selected_depots, lot_obj, include_landfill


def online_bins(arr_filter=None):
    with lock:
        online = [{"id": b["id"], "lat": b["lat"], "lon": b["lon"],
                   "fill": b["fill"], "rate": b["rate"]}
                  for b in bins.values()
                  if bin_status(b) != "offline"
                  and (not arr_filter or b.get("arrondissement") in arr_filter)]
        offline = [b["id"] for b in bins.values()
                   if bin_status(b) == "offline"
                   and (not arr_filter or b.get("arrondissement") in arr_filter)]
    return online, offline


@app.get("/api/arrondissements")
def arrondissements_info():
    """Return OSM polygons + official RGPH 2024 stats + live bin counts per arrondissement."""
    gj = roads.load_arrondissements()
    if not gj:
        return jsonify(geojson=None, stats=[])
    with lock:
        by_arr = {}
        for b in bins.values():
            name = b.get("arrondissement", "")
            by_arr.setdefault(name, []).append((b["fill"], bin_status(b)))
    stats = []
    for feat in gj["features"]:
        p = feat["properties"]
        entries = by_arr.get(p["name"], [])
        n_bins = len(entries)
        full = sum(1 for _, st in entries if st == "full")
        soon = sum(1 for _, st in entries if st == "soon")
        off = sum(1 for _, st in entries if st == "offline")
        avg_fill = round(sum(f for f, _ in entries) / n_bins, 1) if n_bins else 0.0
        stats.append({
            "id": p["id"],
            "name": p["name"],
            "prefecture": p["prefecture"],
            "population_2024": p["population_2024"],
            "area_km2": p.get("area_km2", 0),
            "density_km2": p.get("density_km2", 0),
            "est_tonnes_day": round(p["population_2024"] * config.WASTE_KG_PER_CAPITA_DAY / 1000, 1),
            "bins": n_bins,
            "full": full,
            "soon": soon,
            "offline": off,
            "avg_fill": avg_fill,
        })
    stats.sort(key=lambda s: s["population_2024"], reverse=True)
    return jsonify(geojson=gj, stats=stats,
                   kg_per_capita_day=config.WASTE_KG_PER_CAPITA_DAY)


@app.get("/api/truck")
def truck_info():
    """The truck, fleet choices, real depots, landfill and delegated lots."""
    return jsonify(truck=config.TRUCK, fuel_price=config.FUEL_PRICE_MAD,
                   max_trucks=config.MAX_TRUCKS,
                   truck_choices=config.TRUCK_CHOICES,
                   depots=config.DEPOTS,
                   landfill=config.LANDFILL,
                   lots=config.LOTS,
                   db_stats=db.get_stats_summary())


@app.post("/api/route")
def compute_route():
    global last_plan
    trucks, price, selected_depots, lot_obj, include_landfill = read_options()
    depot_coords = [d["coords"] for d in selected_depots]
    landfill_coords = config.LANDFILL["coords"] if include_landfill else None
    arr_filter = set(lot_obj["arrondissements"]) if lot_obj else None
    sim_hour = state["hour"]
    # freeze the clock while you look at the route, so no new poubelle
    # fills up before the trucks leave
    if not control["paused"]:
        control["paused"] = True
        auto_paused["on"] = True
        db.save_control(control)
    capacity = config.TRUCK["capacity_l"]
    online, offline = online_bins(arr_filter=arr_filter)

    # 1) which poubelles must be collected (SQLite weekly/hourly prediction + threshold)
    chosen = routing.select_bins(online, current_hour=sim_hour, profiles=_profiles)

    # 2) time-optimal routes (traffic + shift limit + Mediouna landfill)
    calc = routing.best_plan(chosen, price, depots=depot_coords,
                             landfill=landfill_coords, hour=sim_hour)

    # 3) the route we keep: the ideal one, or the number you chose
    if trucks == "auto":
        smart = calc["plan"]
        sent = calc["ideal"]
    else:
        smart = routing.plan_routes(chosen, num_trucks=trucks,
                                    capacity_l=capacity, depots=depot_coords,
                                    landfill=landfill_coords, hour=sim_hour)
        sent = trucks

    for r in smart["routes"]:
        d_info = selected_depots[r.get("depot_index", 0)]
        r["depot_name"] = d_info["name"]

    # for comparison: the old way = visit ALL poubelles, with the same
    # trucks (we add trucks if needed so it really visits every one)
    all_garbage = sum(b["fill"] / 100 * config.BIN_VOLUME_L for b in online)
    needed = max(sent, math.ceil(all_garbage / capacity) if online else 1)
    old_way = routing.plan_routes(online, num_trucks=needed,
                                  capacity_l=capacity, time_limit_s=1,
                                  include_paths=False, depots=depot_coords,
                                  landfill=landfill_coords, hour=sim_hour)

    last_plan = smart
    saving = 0
    if old_way["total_km"]:
        saving = round((1 - smart["total_km"] / old_way["total_km"]) * 100, 1)
    fuel_l, cost = routing.fuel_cost(smart["total_km"], price)
    old_fuel_l, old_cost = routing.fuel_cost(old_way["total_km"], price)
    del calc["plan"]
    return jsonify(smart=smart, trucks_sent=sent, mode="auto" if trucks == "auto" else "manual",
                   ideal=calc, old_way_km=old_way["total_km"],
                   saving_percent=saving, chosen=len(chosen),
                   total_online=len(online), offline=offline,
                   fuel_l=fuel_l, cost_mad=cost,
                   old_fuel_l=old_fuel_l, old_cost_mad=old_cost,
                   lot_name=lot_obj["name"] if lot_obj else "Toute la ville (4 lots)",
                   include_landfill=include_landfill,
                   traffic_factor=roads.traffic_factor(sim_hour),
                   db_stats=db.get_stats_summary())


# ---------- 4) the truck goes and empties the poubelles ------------
@app.post("/api/collect")
def collect():
    global last_plan
    if not last_plan:
        return jsonify(ok=False, message="Compute a route first")
    ids = [i for r in last_plan["routes"] for i in r["stops"]]
    updated = []
    with lock:
        to_empty.extend(ids)
        # show them empty on the map right away
        # (the sensor will confirm with its next message)
        for i in ids:
            if i in bins:
                bins[i].update(fill=0.0, rate=None,
                               history=[(bins[i]["hour"], 0.0)])
                updated.append(bins[i])
        state_snap = dict(state)
        ctrl_snap = dict(control)
    last_plan = None
    # the clock STAYS paused, so you can see the green poubelles.
    # Click "Reprendre" on the map to let the time run again.
    auto_paused["on"] = False
    db.save_batch(state_snap, ctrl_snap, updated, [], [])
    return jsonify(ok=True, emptied=ids)


# The simulator asks: "which poubelles did the truck empty?"
# (with real poubelles this is not needed: the sensor sees it is empty)
@app.get("/api/emptied")
def emptied():
    with lock:
        ids = list(to_empty)
        to_empty.clear()
    return jsonify(ids=ids)


# ---------- 5) pause / reset buttons -------------------------------
# The simulator asks this every second to know what to do.
@app.get("/api/control")
def get_control():
    return jsonify(control)


@app.post("/api/pause")
def pause():
    """Pause the time, or start it again (same button)."""
    control["paused"] = not control["paused"]
    auto_paused["on"] = False
    db.save_control(control)
    return jsonify(control)


@app.post("/api/reset")
def reset():
    """Forget everything and restart the city from Day 1."""
    global last_plan
    with lock:
        control["generation"] += 1
        control["paused"] = False
        auto_paused["on"] = False
        bins.clear()
        to_empty.clear()
        _profiles.clear()
        state["hour"] = 0
        last_plan = None
        ctrl_snap = dict(control)
    db.reset_all(ctrl_snap)
    return jsonify(control)


@app.get("/")
def home():
    return render_template("index.html")


if __name__ == "__main__":
    roads.load_graph()          # load the real streets (download the 1st time)
    for d in config.DEPOTS:
        _warm_queue.put(d["coords"])
    _warm_queue.put(config.LANDFILL["coords"])
    print("Platform running -> open http://127.0.0.1:5000 in your browser")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
