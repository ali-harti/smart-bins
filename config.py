# =============================================================
#  config.py  -  All the settings of the project in ONE place.
#  Change a number here and the whole project uses the new value.
# =============================================================

# --- The city (a zone of Casablanca, around Maarif) ---------------
# The fake poubelles are placed randomly inside this rectangle.
AREA_LAT_MIN = 33.570
AREA_LAT_MAX = 33.592
AREA_LON_MIN = -7.645
AREA_LON_MAX = -7.610

# Where the garbage trucks start and come back (the "depot").
DEPOT = (33.5705, -7.6440)

# --- The poubelles ------------------------------------------------
NUM_BINS = 120           # how many fake poubelles
BIN_HEIGHT_CM = 100      # height of a poubelle
BIN_VOLUME_L = 660       # big street container (660 L) like in Casablanca
SENSOR_OFFSET_CM = 5     # the sensor sits 5 cm above the top of the poubelle

# --- The rules of the platform -------------------------------------
THRESHOLD = 70           # a poubelle at 70 % or more must be collected
HORIZON_HOURS = 24       # also collect it if it will be full within 24 h
OFFLINE_AFTER_HOURS = 3  # no message for 3 h -> sensor is "offline"

# --- The trucks ---------------------------------------------------
# Price of diesel (gasoil) in Morocco, in MAD per litre.
FUEL_PRICE_MAD = 16.76

# The truck: Ford Trucks 1833 with a compactor body (benne tasseuse).
# Derichebourg uses Ford Trucks for garbage collection in Casablanca.
#   fuel_l_100km : litres of gasoil per 100 km in the city
#   capacity_l   : litres of garbage from the poubelles it can take
#                  (the truck compresses the garbage about 2.5 times)
# These are ESTIMATES: Ford doesn't publish a fuel figure for its
# garbage trucks. Studies measure 57 to 141 L/100 km for a 26 t
# collection truck (stop and start all the time).
TRUCK = {"name": "Ford Trucks 1833 - benne tasseuse 16 m3",
         "fuel_l_100km": 65, "capacity_l": 40000}

MAX_TRUCKS = 5           # the most trucks the platform may send
NUM_TRUCKS = 2           # used only by old tests
TRUCK_CAPACITY_L = TRUCK["capacity_l"]

# Roads are not straight lines. We multiply the straight distance
# by 1.3 to get a realistic road distance.
ROAD_FACTOR = 1.3

# --- The simulation -------------------------------------------------
SERVER_URL = "http://127.0.0.1:5000"
SECONDS_PER_SIM_HOUR = 1.0   # 1 real second = 1 hour in the fake city
RANDOM_SEED = 42             # same seed = same city every time
