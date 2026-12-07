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
import threading

from flask import Flask, jsonify, render_template, request

import config
import roads
import routing

app = Flask(__name__)
lock = threading.Lock()

bins = {}            # bin_id -> info about that poubelle
last_plan = None     # the last route computed
to_empty = []        # poubelles the truck has emptied (sent to the simulator)
state = {"hour": 0}  # current time of the city (in hours)

# Buttons of the map: pause the time / reset the city.
# "generation" goes +1 at every reset, so old messages are ignored.
control = {"paused": False, "generation": 0}
auto_paused = {"on": False}   # the clock was paused by "Calculer le trajet"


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
@app.post("/api/reading")
def receive_reading():
    data = request.get_json(force=True)
    fill = routing.distance_to_fill(float(data["distance_cm"]))
    hour = float(data["hour"])
    with lock:
        # a message sent before a reset is ignored
        # (real sensors don't send "generation", so they are always accepted)
        if data.get("generation", control["generation"]) != control["generation"]:
            return jsonify(ok=False, message="old message ignored (city was reset)")
        state["hour"] = max(state["hour"], hour)
        b = bins.setdefault(data["bin_id"], {
            "id": data["bin_id"], "history": [], "rate": None})
        # if the level dropped, the poubelle was emptied:
        # start a new history
        if b["history"] and fill < b["history"][-1][1] - 10:
            b["history"] = []
        b["history"].append((hour, fill))
        b["history"] = b["history"][-48:]      # keep the last 48 readings
        b.update(lat=float(data["lat"]), lon=float(data["lon"]),
                 fill=fill, hour=hour, distance_cm=float(data["distance_cm"]),
                 rate=routing.estimate_rate(b["history"]))
    return jsonify(ok=True, fill=fill)


# ---------- 2) the map asks for all poubelles ----------------------
@app.get("/api/bins")
def list_bins():
    with lock:
        out = [{"id": b["id"], "lat": b["lat"], "lon": b["lon"],
                "fill": b["fill"], "status": bin_status(b),
                "rate_per_day": round((b["rate"] or 0) * 24, 1)}
               for b in bins.values()]
        return jsonify(hour=state["hour"], depot=config.DEPOT,
                       threshold=config.THRESHOLD, paused=control["paused"],
                       generation=control["generation"], bins=out)


# ---------- 3) compute the best route + ideal number of trucks -----
def read_options():
    """Read the choices made on the map: number of trucks
    ("auto" = let the platform find the ideal number) and gasoil price."""
    data = request.get_json(silent=True) or {}
    trucks = data.get("num_trucks", "auto")
    if trucks != "auto":
        trucks = max(1, min(config.MAX_TRUCKS, int(trucks)))
    price = float(data.get("fuel_price", config.FUEL_PRICE_MAD))
    return trucks, price


def online_bins():
    with lock:
        online = [{"id": b["id"], "lat": b["lat"], "lon": b["lon"],
                   "fill": b["fill"], "rate": b["rate"]}
                  for b in bins.values() if bin_status(b) != "offline"]
        offline = [b["id"] for b in bins.values() if bin_status(b) == "offline"]
    return online, offline


@app.get("/api/truck")
def truck_info():
    """The truck used by the platform (shown on the map)."""
    return jsonify(truck=config.TRUCK, fuel_price=config.FUEL_PRICE_MAD,
                   max_trucks=config.MAX_TRUCKS)


@app.post("/api/route")
def compute_route():
    global last_plan
    trucks, price = read_options()
    # freeze the clock while you look at the route, so no new poubelle
    # fills up before the trucks leave
    if not control["paused"]:
        control["paused"] = True
        auto_paused["on"] = True
    capacity = config.TRUCK["capacity_l"]
    online, offline = online_bins()

    # 1) which poubelles must be collected
    chosen = routing.select_bins(online)

    # 2) routes for 1, 2, 3... trucks -> km -> gasoil -> ideal number
    calc = routing.best_plan(chosen, price)

    # 3) the route we keep: the ideal one, or the number you chose
    if trucks == "auto":
        smart = calc["plan"]
        sent = calc["ideal"]
    else:
        smart = routing.plan_routes(chosen, num_trucks=trucks, capacity_l=capacity)
        sent = trucks

    # for comparison: the old way = visit ALL poubelles, with the same
    # trucks (we add trucks if needed so it really visits every one)
    all_garbage = sum(b["fill"] / 100 * config.BIN_VOLUME_L for b in online)
    needed = max(sent, math.ceil(all_garbage / capacity) if online else 1)
    old_way = routing.plan_routes(online, num_trucks=needed,
                                  capacity_l=capacity, time_limit_s=1)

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
                   old_fuel_l=old_fuel_l, old_cost_mad=old_cost)


# ---------- 4) the truck goes and empties the poubelles ------------
@app.post("/api/collect")
def collect():
    global last_plan
    if not last_plan:
        return jsonify(ok=False, message="Compute a route first")
    ids = [i for r in last_plan["routes"] for i in r["stops"]]
    with lock:
        to_empty.extend(ids)
        # show them empty on the map right away
        # (the sensor will confirm with its next message)
        for i in ids:
            if i in bins:
                bins[i].update(fill=0.0, rate=None,
                               history=[(bins[i]["hour"], 0.0)])
    last_plan = None
    # the clock STAYS paused, so you can see the green poubelles.
    # Click "Reprendre" on the map to let the time run again.
    auto_paused["on"] = False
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
        state["hour"] = 0
        last_plan = None
    return jsonify(control)


@app.get("/")
def home():
    return render_template("index.html")


if __name__ == "__main__":
    roads.load_graph()          # load the real streets (download the 1st time)
    print("Platform running -> open http://127.0.0.1:5000 in your browser")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
