# =============================================================
#  compare.py  -  The PROOF that the smart route is better.
#  It simulates 14 days in the fake city (very fast, no server
#  needed) and compares 3 ways of collecting garbage:
#    A) Old way      : every day, visit ALL poubelles
#    B) Threshold    : every day, visit poubelles >= 70 %
#    C) Smart        : >= 70 % OR will be full before tomorrow
#
#  Run it with:   python compare.py      (takes about 1 minute)
# =============================================================
import random

import config
import routing
from bin_model import create_city

DAYS = 14
COLLECTION_HOUR = 6        # trucks leave every morning at 6h


def run(strategy):
    city = create_city()                  # same city for each strategy
    rng = random.Random(1)
    history = {b.id: [] for b in city}    # what the platform has seen
    km = stops = wasted = 0

    for hour in range(1, DAYS * 24 + 1):
        for b in city:
            b.step(hour)
            if rng.random() > 0.02:       # 2 % of messages are lost
                fill = routing.distance_to_fill(b.sensor_distance_cm())
                history[b.id].append((hour, fill))

        if hour % 24 != COLLECTION_HOUR:
            continue

        seen = []
        for b in city:
            if history[b.id]:
                h = history[b.id]
                seen.append({"id": b.id, "lat": b.lat, "lon": b.lon,
                             "fill": h[-1][1], "rate": routing.estimate_rate(h)})

        if strategy == "A":
            chosen = seen
        elif strategy == "B":
            chosen = [s for s in seen if s["fill"] >= config.THRESHOLD]
        else:
            chosen = routing.select_bins(seen)

        plan = routing.plan_routes(chosen, time_limit_s=1)
        km += plan["total_km"]
        visited = {i for r in plan["routes"] for i in r["stops"]}
        for b in city:
            if b.id in visited:
                stops += 1
                if b.fill < 30:
                    wasted += 1           # truck came for almost nothing
                b.empty()
                history[b.id] = []

    overflow_hours = sum(b.overflow_hours for b in city)
    fuel_l, cost = routing.fuel_cost(km)
    return {"km": round(km, 1), "stops": stops, "wasted": wasted,
            "overflow": overflow_hours, "fuel": fuel_l, "cost": cost}


if __name__ == "__main__":
    names = {"A": "Old way (all bins)",
             "B": "Threshold only (>= 70 %)",
             "C": "Smart (70 % + prediction)"}
    results = {}
    for key in "ABC":
        print(f"Simulating {DAYS} days: {names[key]} ...")
        results[key] = run(key)

    print()
    truck = config.TRUCK
    print(f"Truck: {truck['name']} ({truck['fuel_l_100km']} L/100 km), "
          f"gasoil {config.FUEL_PRICE_MAD} MAD/L\n")
    print(f"{'Strategy':28} {'km':>7} {'gasoil L':>9} {'cost MAD':>10} "
          f"{'stops':>6} {'wasted':>7} {'overflow h':>11}")
    print("-" * 84)
    for key in "ABC":
        r = results[key]
        print(f"{names[key]:28} {r['km']:>7} {r['fuel']:>9} {r['cost']:>10} "
              f"{r['stops']:>6} {r['wasted']:>7} {r['overflow']:>11}")
    print()
    print("km         = total distance driven by the trucks")
    print("stops      = number of poubelles emptied")
    print("wasted     = stops where the poubelle was less than 30 % full")
    print("overflow h = hours where a poubelle was full and garbage was on the street")
    saving = (1 - results["C"]["km"] / results["A"]["km"]) * 100
    print(f"\nSmart route saves {saving:.0f} % of the kilometres compared to the old way,")
    print(f"= {results['A']['cost'] - results['C']['cost']:.2f} MAD of gasoil in {DAYS} days.")
