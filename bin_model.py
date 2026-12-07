# =============================================================
#  bin_model.py  -  The FAKE poubelles.
#  This file replaces the real hardware. Each FakeBin behaves like
#  a real poubelle with an ultrasonic sensor on top of it.
# =============================================================
import math
import random

import numpy as np

import config
import roads

# How fast each type of street fills a poubelle (% per day: min, max)
ZONES = {
    "residential": (15, 30),   # quiet street
    "commercial": (30, 55),    # shops, cafes
    "market": (55, 85),        # souk / market: fills very fast
}

# People throw more garbage during the day than at night.
# weight for each hour of the day (0h .. 23h)
_WEIGHTS = ([0.3] * 7 +      # 0h - 6h   (night)
            [1.3] * 5 +      # 7h - 11h  (morning)
            [1.6] * 3 +      # 12h - 14h (lunch)
            [1.3] * 5 +      # 15h - 19h (afternoon)
            [0.7] * 4)       # 20h - 23h (evening)
_TOTAL = sum(_WEIGHTS)
HOUR_FACTOR = [w * 24 / _TOTAL for w in _WEIGHTS]

# Weekly cycle (day 0..6): slightly higher activity around Friday/weekend
DAY_FACTOR = [1.0, 0.98, 1.0, 1.02, 1.12, 1.15, 1.08]


class FakeBin:
    """One fake poubelle with a fake sensor."""

    def __init__(self, bin_id, lat, lon, zone, rng, arr_info=None,
                 density_factor=1.0, poi_label=""):
        self.id = bin_id
        self.lat = lat
        self.lon = lon
        self.zone = zone
        self.poi_label = poi_label
        self.rng = rng
        self.arrondissement = arr_info["name"] if arr_info else "Casablanca"
        self.prefecture = arr_info["prefecture"] if arr_info else "Casablanca"
        self.population_2024 = arr_info["population_2024"] if arr_info else 0
        self.density_km2 = arr_info.get("density_km2", 0) if arr_info else 0
        low, high = ZONES[zone]
        self.daily_rate = rng.uniform(low, high) * density_factor   # % per day
        self.fill = rng.uniform(0, 50)                              # start level in %
        self.overflow_hours = 0                                     # hours spent at 100 %

    def step(self, hour):
        """Advance time by 1 hour: some garbage is added."""
        day_w = DAY_FACTOR[(int(hour) // 24) % 7]
        hourly = self.daily_rate / 24 * HOUR_FACTOR[int(hour) % 24] * day_w
        self.fill += hourly * self.rng.uniform(0.7, 1.3)
        if self.fill >= 100:
            self.fill = 100
            self.overflow_hours += 1      # garbage is now on the street!

    def empty(self):
        """The truck empties the poubelle (a little rest stays inside)."""
        self.fill = self.rng.uniform(0, 3)

    def sensor_distance_cm(self):
        """What a real ultrasonic sensor (HC-SR04) would measure:
        the distance between the sensor and the top of the garbage."""
        empty_space = config.BIN_HEIGHT_CM * (1 - self.fill / 100)
        noise = self.rng.gauss(0, 1.5)          # real sensors are not perfect
        return round(config.SENSOR_OFFSET_CM + empty_space + noise, 1)


def _density_factor(arr_info, min_d, max_d):
    """Scale fill speed smoothly from real RGPH 2024 density (hab/km2):
    0.75x in lowest-density districts (Anfa) up to 1.30x in densest districts."""
    if not arr_info or max_d <= min_d:
        return 1.0
    d = arr_info.get("density_km2", min_d)
    norm = (d - min_d) / (max_d - min_d)
    return 0.75 + 0.55 * norm


class _PoiClassifier:
    """Classify coordinates into market / commercial / residential using real OSM POIs."""

    def __init__(self):
        pois = roads.load_pois() or {}
        mkts = pois.get("markets", [])
        comm = pois.get("commercial", [])
        self.mkt_names = [m.get("name", "Marche") for m in mkts]
        self.mkt_coords = np.array([[m["lat"], m["lon"]] for m in mkts], dtype=np.float64) if mkts else None
        self.com_coords = np.array(comm, dtype=np.float64) if comm else None

    def classify(self, lat, lon, rng):
        cos_lat = math.cos(math.radians(lat))
        if self.mkt_coords is not None:
            dy = (self.mkt_coords[:, 0] - lat) * 111000.0
            dx = (self.mkt_coords[:, 1] - lon) * 111000.0 * cos_lat
            d2 = dx * dx + dy * dy
            idx = int(np.argmin(d2))
            if d2[idx] <= 300.0 * 300.0:
                return "market", self.mkt_names[idx]
        if self.com_coords is not None:
            dy = (self.com_coords[:, 0] - lat) * 111000.0
            dx = (self.com_coords[:, 1] - lon) * 111000.0 * cos_lat
            d2 = dx * dx + dy * dy
            if int(np.sum(d2 <= 180.0 * 180.0)) >= 2 or float(np.min(d2)) <= 90.0 * 90.0:
                return "commercial", "Zone commercante OSM"
        if self.mkt_coords is None and self.com_coords is None:
            return rng.choices(["residential", "commercial", "market"], weights=[60, 30, 10])[0], ""
        return "residential", ""


def create_city(seed=config.RANDOM_SEED):
    """Create all the fake poubelles across Casablanca's 16 arrondissements,
    proportional to official RGPH 2024 (HCP) population and classified via OSM POIs."""
    rng = random.Random(seed)
    places = None
    min_d, max_d = 0, 0
    if roads.available():
        places = roads.street_points_by_arrondissement(config.NUM_BINS, seed)
        densities = [p[2]["density_km2"] for p in places if p[2] and "density_km2" in p[2]]
        if densities:
            min_d, max_d = min(densities), max(densities)
    classifier = _PoiClassifier()
    bins = []
    for i in range(1, config.NUM_BINS + 1):
        arr_info = None
        if places and i <= len(places):
            lat, lon, arr_info = places[i - 1]
        else:
            lat = rng.uniform(config.AREA_LAT_MIN, config.AREA_LAT_MAX)
            lon = rng.uniform(config.AREA_LON_MIN, config.AREA_LON_MAX)
        zone, poi_label = classifier.classify(lat, lon, rng)
        factor = _density_factor(arr_info, min_d, max_d)
        bins.append(FakeBin(i, lat, lon, zone, rng, arr_info=arr_info,
                            density_factor=factor, poi_label=poi_label))
    return bins
