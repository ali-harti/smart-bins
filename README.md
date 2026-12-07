# Smart Bins - Collecte intelligente des poubelles (Casablanca)

A platform that knows how full every poubelle is and computes the best
route for the garbage trucks, along the real streets (like a GPS). For now the poubelles are **simulated**
(fake sensors). Later, real sensors (ESP32 + ultrasonic sensor) can
replace them without changing the platform.

## What each file does

| File | Role (simple words) |
|---|---|
| `config.py` | All the settings (number of bins, threshold 70 %, trucks...) |
| `bin_model.py` | The **fake poubelles**: they fill up over time, like real ones |
| `simulator.py` | The **fake city**: every second = 1 hour, each bin sends its level |
| `server.py` | The **platform**: receives the levels, computes the route, serves the map |
| `roads.py` | The **real streets** of Casablanca (OpenStreetMap), so routes follow the roads like a GPS |
| `routing.py` | The **brain**: picks the bins to collect + best route (Google OR-Tools) |
| `templates/index.html` | The **map** you see in the browser |
| `compare.py` | The **proof**: 14 simulated days, old way vs smart way |

## Install (Windows, only once)

1. Install Python 3.10 or newer from https://www.python.org/downloads/
   (during install, tick **"Add Python to PATH"**).
2. Open this folder in Cursor (File > Open Folder).
3. Open a terminal (Terminal > New Terminal) and type:

```
pip install -r requirements.txt
```

## Download the streets (only once, needs internet)

```
python roads.py
```

This downloads the streets of the zone from OpenStreetMap (about 30 seconds) and saves
them in `roads_casablanca.graphml`. After that, everything works offline. Delete that
file if you change the zone in `config.py`, so it downloads the new zone.

## Run it

**Terminal 1** - start the platform:
```
python server.py
```

**Terminal 2** (click the **+** in the terminal panel) - start the fake city:
```
python simulator.py
```

Open **http://127.0.0.1:5000** in your browser.

- Watch the poubelles change colour (green > yellow > red).
- Click **"1. Calculer le meilleur trajet"**: the routes of the trucks appear.
- Click **"2. Envoyer les camions"**: the trucks empty those poubelles (they turn green).
  The clock stays paused so you can see the result. Click **"Reprendre"** to let the
  time run again (the poubelles will slowly fill up again).
- **Nombre de camions**: "Auto (ideal)" lets the platform choose, or pick 1 to 5 yourself.
  **Gasoil**: price in MAD/L (16.76 by default).
- **"1. Calculer le meilleur trajet"** pauses the clock (so no poubelle fills up while you
  look at the route) and does everything in ONE step:
  1. picks the poubelles to collect (>= 70 % or full before tomorrow),
  2. computes a route for 1, 2, 3... trucks,
  3. turns each route's km into litres of gasoil and MAD,
  4. keeps the smallest number of trucks that collects everything (= ideal),
     and draws that route on the map. A table shows the other numbers too.
- **Pause / Reprendre**: freezes the time of the city (useful to explain the map
  during a presentation), then starts it again.
- **Reinitialiser**: restarts the city from Day 1, with the poubelles back at their
  starting levels.
- After about 2 minutes (2 days in the city), poubelle 7 goes **grey**: its battery
  "died". The platform detects it.

Stop everything with **Ctrl + C** in each terminal.

## The proof (for your report)

```
python compare.py
```

Simulates 14 days (about 1 minute) with 120 poubelles and Ford Trucks 1833
(65 L/100 km, gasoil 16.76 MAD/L). Result:

| Strategy | km | gasoil (L) | cost (MAD) | stops | wasted | overflow hours |
|---|---|---|---|---|---|---|
| Old way (all bins every day) | 443 | 288 | 4 828 | 1680 | 829 | 0 |
| Threshold only (>= 70 %) | 270 | 176 | 2 945 | 635 | 0 | 980 |
| Smart (70 % + prediction) | 286 | 186 | 3 115 | 702 | 0 | 141 |

(Example from a test run. With the real streets of Casablanca your numbers will be a
bit different: run `python compare.py` and use YOUR numbers in the report.)

- The smart way drives **about 35 % fewer km** = **about 1 700 MAD of gasoil saved in 14 days**
  for this small zone, and never comes for an almost empty bin.
- Using only the threshold saves km but lets bins overflow. **The prediction**
  (collect a bin if it will be full before tomorrow) removes most of the overflows.

## The truck (config.py)

**Ford Trucks 1833 with a 16 m3 compactor body** (Derichebourg uses Ford Trucks for
garbage collection in Casablanca): 65 L/100 km, carries 40 000 L of bin garbage.

The fuel number is an **estimate**: Ford doesn't publish a figure for its garbage
trucks. Studies measure 57 to 141 L/100 km for a 26 t collection truck, because it
stops and starts all the time. Change it in `TRUCK` if you find better data.

## How the fake sensor works

A real ultrasonic sensor on top of the poubelle measures the distance to the garbage:
big distance = empty, small distance = full. The fake bin computes the same
distance (with a little noise), and the platform converts it to a percentage
(`routing.distance_to_fill`).

## Adding real hardware later

A real ESP32 only needs to send this message to the platform (HTTP POST):

```
POST http://<PC-IP>:5000/api/reading
{"bin_id": 61, "lat": 33.58, "lon": -7.62, "distance_cm": 25.0, "hour": 30}
```

That is exactly what `simulator.py` sends, so nothing else changes.
(To accept devices from the network, change `host="127.0.0.1"` to
`host="0.0.0.0"` at the bottom of `server.py`.)

## Limits (to mention in the report)

- Routes use the real streets and one-way rules from OpenStreetMap, but not traffic,
  roadworks or streets too narrow for a big truck.
- Data is kept in memory: it is lost when the server stops. Next step: a database
  (SQLite / PostgreSQL).
- The fill speeds are invented; real data would make the prediction better.
- Fuel = km x L/100 km only. Real trucks also burn fuel when idling and compacting,
  and the ideal number of trucks does not yet include driver salaries or the
  working-time limit of a shift.
