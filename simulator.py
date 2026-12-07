# =============================================================
#  simulator.py  -  The FAKE CITY.
#  Every second (= 1 hour in the fake city), each fake poubelle
#  gets a bit fuller and its sensor sends a message to the platform.
#
#  Start the platform first (python server.py), then run:
#      python simulator.py
#  Stop it with Ctrl + C
# =============================================================
import time

import requests

import config
from bin_model import create_city

BROKEN_BINS = {7, 142, 305, 488}   # sensors whose batteries die after 2 days
BROKEN_AFTER_HOUR = 48


def get_control(session):
    """Ask the platform: is the time paused? was the city reset?"""
    try:
        return session.get(config.SERVER_URL + "/api/control", timeout=2).json()
    except requests.RequestException:
        return None


def make_reading(b, hour, generation):
    """Build one sensor reading payload."""
    return {"bin_id": b.id, "lat": b.lat, "lon": b.lon,
            "distance_cm": b.sensor_distance_cm(), "hour": hour,
            "generation": generation,
            "arrondissement": b.arrondissement,
            "prefecture": b.prefecture,
            "zone": b.zone,
            "poi_label": b.poi_label}


def apply_emptied(session, city, hour, generation):
    """Ask the platform which poubelles the trucks emptied, empty them,
    and send their new level RIGHT AWAY (works even when paused)."""
    try:
        ids = session.get(config.SERVER_URL + "/api/emptied", timeout=2).json()["ids"]
        batch = []
        for b in city:
            if b.id in ids:
                b.empty()
                batch.append(make_reading(b, hour, generation))
        if batch:
            session.post(config.SERVER_URL + "/api/readings", json=batch, timeout=5)
            print(f"  Truck emptied {len(ids)} poubelles: {ids}")
    except requests.RequestException:
        pass


def main():
    session = requests.Session()
    city = create_city()
    hour = 0
    control = get_control(session) or {"paused": False, "generation": 0}
    generation = control["generation"]
    was_paused = False
    print(f"Fake city created: {len(city)} poubelles. Sending to {config.SERVER_URL}")
    while True:
        control = get_control(session)
        if control is None:
            print("Cannot reach the platform. Is server.py running?")
            time.sleep(2)
            continue

        # "Reinitialiser" button: start the city again from Day 1
        if control["generation"] != generation:
            generation = control["generation"]
            city = create_city()
            hour = 0
            print("\n*** City reset: back to Day 1 ***\n")

        # did the trucks empty some poubelles? (also while paused)
        apply_emptied(session, city, hour, generation)

        # "Pause" button: the time does not move
        if control["paused"]:
            if not was_paused:
                print("|| Time paused (click 'Reprendre' on the map)")
            was_paused = True
            time.sleep(0.5)
            continue
        if was_paused:
            print(">> Time running again")
            was_paused = False

        hour += 1
        batch = []
        for b in city:
            b.step(hour)
            # simulate real problems: 2 % of messages get lost,
            # and a few sensors stop working (dead battery)
            if b.rng.random() < 0.02:
                continue
            if b.id in BROKEN_BINS and hour > BROKEN_AFTER_HOUR:
                continue
            batch.append(make_reading(b, hour, generation))

        try:
            session.post(config.SERVER_URL + "/api/readings", json=batch, timeout=5)
        except requests.RequestException:
            print("Cannot reach the platform. Is server.py running?")
            time.sleep(2)
            continue

        full = sum(1 for b in city if b.fill >= config.THRESHOLD)
        overflow = sum(1 for b in city if b.fill >= 100)
        print(f"Day {hour // 24 + 1}, {hour % 24:02d}h | messages sent: {len(batch)} | "
              f"full (>= {config.THRESHOLD}%): {full} | overflowing: {overflow}")
        time.sleep(config.SECONDS_PER_SIM_HOUR)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nSimulator stopped.")
