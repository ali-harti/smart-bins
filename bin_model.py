# =============================================================
#  bin_model.py  -  The FAKE poubelles.
#  This file replaces the real hardware. Each FakeBin behaves like
#  a real poubelle with an ultrasonic sensor on top of it.
# =============================================================
import random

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


class FakeBin:
    """One fake poubelle with a fake sensor."""

    def __init__(self, bin_id, lat, lon, zone, rng):
        self.id = bin_id
        self.lat = lat
        self.lon = lon
        self.zone = zone
        self.rng = rng
        low, high = ZONES[zone]
        self.daily_rate = rng.uniform(low, high)   # % per day
        self.fill = rng.uniform(0, 50)             # start level in %
        self.overflow_hours = 0                    # hours spent at 100 %

    def step(self, hour):
        """Advance time by 1 hour: some garbage is added."""
        hourly = self.daily_rate / 24 * HOUR_FACTOR[hour % 24]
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


def create_city(seed=config.RANDOM_SEED):
    """Create all the fake poubelles.
    With the street map: each poubelle is placed ON a real street.
    Without it: random places in the zone."""
    rng = random.Random(seed)
    places = None
    if roads.available():
        places = roads.street_points(config.NUM_BINS, seed)
    bins = []
    for i in range(1, config.NUM_BINS + 1):
        if places and i <= len(places):
            lat, lon = places[i - 1]
        else:
            lat = rng.uniform(config.AREA_LAT_MIN, config.AREA_LAT_MAX)
            lon = rng.uniform(config.AREA_LON_MIN, config.AREA_LON_MAX)
        zone = rng.choices(["residential", "commercial", "market"],
                           weights=[60, 30, 10])[0]
        bins.append(FakeBin(i, lat, lon, zone, rng))
    return bins
