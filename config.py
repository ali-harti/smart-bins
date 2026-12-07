# =============================================================
#  config.py  -  All the settings of the project in ONE place.
#  Change a number here and the whole project uses the new value.
# =============================================================

# --- The city (all regions of Casablanca + Mediouna landfill corridor)
# The fake poubelles are spread across the 16 arrondissements of Casablanca.
AREA_LAT_MIN = 33.475
AREA_LAT_MAX = 33.614
AREA_LON_MIN = -7.699
AREA_LON_MAX = -7.481

# Controlled landfill / CEV of Casablanca (Mediouna, El Majjatia Ouled Taleb, RR315)
LANDFILL = {
    "id": "mediouna",
    "name": "Decharge controlee / CEV de Mediouna",
    "address": "RR315, El Majjatia Ouled Taleb, Mediouna",
    "coords": (33.47857, -7.54080),
}

# 4 delegated waste management lots of Casablanca (Casa Baia supervision)
LOTS = [
    {
        "id": "lot1",
        "name": "Lot 1 - Casa-Anfa & Al Fida-Mers Sultan (Arma)",
        "operator": "Arma",
        "arrondissements": ["Anfa", "El Maârif", "Sidi Belyout", "Al Fida", "Mers Sultan"],
        "depots": ["casa_baia", "averda_anfa"],
    },
    {
        "id": "lot2",
        "name": "Lot 2 - Hay Hassani & Ain Chock (Arma)",
        "operator": "Arma",
        "arrondissements": ["Hay Hassani", "Aïn Chock"],
        "depots": ["averda_anfa"],
    },
    {
        "id": "lot3",
        "name": "Lot 3 - Ben M'sik & Moulay Rachid",
        "operator": "Secteur Ben M'sik / Moulay Rachid",
        "arrondissements": ["Ben M'sick", "Sbata", "Moulay Rachid", "Sidi Othmane"],
        "depots": ["anoual"],
    },
    {
        "id": "lot4",
        "name": "Lot 4 - Ain Sebaa, Hay Mohammadi & Sidi Bernoussi (SOS NDD)",
        "operator": "SOS NDD",
        "arrondissements": [
            "Aïn Sebaâ",
            "Hay Mohammadi",
            "Assoukhour Assawda (Roches Noires)",
            "Sidi Bernoussi",
            "Sidi Moumen",
        ],
        "depots": ["sos_sidi_moumen", "oukacha_ain_sebaa"],
    },
]

# Where the garbage trucks start and come back.
# Real waste-management sites in Casablanca (verified addresses + OSM coordinates):
#   - Casa Baia (SDL propreté): 14 Avenue Mers Sultan
#   - Averda Maroc (Casa Anfa): 1 Rue des Plateformes
#   - Base Boulevard Anoual: 213 Boulevard Anoual, Sidi Othmane
#   - SOS NDD (Sidi Moumen): Lotissement Al Azhar, Sidi Moumen
#   - Zone Industrielle Oukacha: Route de Zenata, Ain Sebaa
DEPOTS = [
    {
        "id": "casa_baia",
        "name": "Casa Baia - Centre-Ville (Mers Sultan)",
        "operator": "Casa Baia (SDL)",
        "address": "14 Avenue Mers Sultan, Casablanca",
        "coords": (33.58963, -7.61929),
    },
    {
        "id": "averda_anfa",
        "name": "Casa Anfa (Rue des Plateformes)",
        "operator": "Averda Maroc",
        "address": "1 Rue des Plateformes, Casa Anfa, Casablanca",
        "coords": (33.55969, -7.65319),
    },
    {
        "id": "anoual",
        "name": "Boulevard Anoual (Centre-Est)",
        "operator": "Averda (base Anoual)",
        "address": "213 Boulevard Anoual, Sidi Othmane, Casablanca",
        "coords": (33.56577, -7.56749),
    },
    {
        "id": "sos_sidi_moumen",
        "name": "SOS NDD - Sidi Moumen (Al Azhar)",
        "operator": "SOS NDD",
        "address": "Lotissement Al Azhar, Sidi Moumen, Casablanca",
        "coords": (33.60173, -7.49102),
    },
    {
        "id": "oukacha_ain_sebaa",
        "name": "Zone Industrielle Oukacha (Ain Sebaa)",
        "operator": "Secteur Nord-Est",
        "address": "Route de Zenata, Oukacha, Ain Sebaa, Casablanca",
        "coords": (33.61575, -7.55192),
    },
]
DEPOT = DEPOTS[0]["coords"]

# --- The poubelles ------------------------------------------------
NUM_BINS = 600           # realistic city-wide network across Casablanca
BIN_HEIGHT_CM = 100      # height of a poubelle
BIN_VOLUME_L = 660       # big street container (660 L) like in Casablanca
SENSOR_OFFSET_CM = 5     # the sensor sits 5 cm above the top of the poubelle

# Official urban waste generation rate in Casablanca: 0.80 - 1.0 kg/inhabitant/day
# (~3,500 - 4,000 t/day city-wide with commercial/assimilated waste).
WASTE_KG_PER_CAPITA_DAY = 0.85
ARRONDISSEMENTS_FILE = "casablanca_arrondissements.geojson"
POIS_FILE = "casablanca_pois.json"
DB_FILE = "smart_bins.db"

# Shift & heavy-truck (26 t) operational constraints
BIN_SERVICE_SECONDS = 90        # 1.5 min to stop and lift/empty a 660 L bin
LANDFILL_DUMP_SECONDS = 900     # 15 min weighbridge + unloading at Mediouna
MAX_SHIFT_SECONDS = 8 * 3600    # 8-hour shift per truck crew
MIN_TRUCK_WIDTH_M = 3.5         # narrow derbs / living_street penalized for 26 t truck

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

# Real Casablanca fleet data (delegated contracts): 160 bennes tasseuses
# deployed across Casablanca's sectors (out of ~350-374 total vehicles).
MAX_TRUCKS = 160
TRUCK_CHOICES = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 80, 100, 120, 160]
NUM_TRUCKS = 2           # used only by old tests
TRUCK_CAPACITY_L = TRUCK["capacity_l"]

# Roads are not straight lines. We multiply the straight distance
# by 1.3 to get a realistic road distance.
ROAD_FACTOR = 1.3

# --- The simulation -------------------------------------------------
SERVER_URL = "http://127.0.0.1:5000"
SECONDS_PER_SIM_HOUR = 1.0   # 1 real second = 1 hour in the fake city
RANDOM_SEED = 42             # same seed = same city every time
