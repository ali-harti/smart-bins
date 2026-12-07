"""SQLite persistence and weekly/hourly historical fill-rate learning."""
import json
import os
import sqlite3
import threading

import config

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), config.DB_FILE)
_lock = threading.Lock()
_conn = None


def _get_conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _conn.executescript("""
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS bins (
                id INTEGER PRIMARY KEY,
                lat REAL,
                lon REAL,
                fill REAL,
                hour REAL,
                distance_cm REAL,
                rate REAL,
                arrondissement TEXT,
                prefecture TEXT,
                zone TEXT,
                poi_label TEXT,
                history_json TEXT
            );
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bin_id INTEGER,
                sim_hour REAL,
                hour_of_week INTEGER,
                fill REAL
            );
            CREATE INDEX IF NOT EXISTS idx_readings_bin_hour
                ON readings (bin_id, sim_hour);
            CREATE TABLE IF NOT EXISTS hourly_stats (
                bin_id INTEGER,
                hour_of_week INTEGER,
                sum_rate REAL,
                cnt INTEGER,
                PRIMARY KEY (bin_id, hour_of_week)
            );
        """)
        _conn.commit()
    return _conn


def load_state():
    """Restore persisted simulation state, bins, and learned hourly profiles."""
    with _lock:
        conn = _get_conn()
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        state = {"hour": float(meta.get("hour", 0))}
        control = {
            "paused": meta.get("paused", "0") == "1",
            "generation": int(meta.get("generation", 0)),
        }
        bins = {}
        rows = conn.execute(
            "SELECT id, lat, lon, fill, hour, distance_cm, rate, "
            "arrondissement, prefecture, zone, poi_label, history_json FROM bins"
        ).fetchall()
        for row in rows:
            bid, lat, lon, fill, hr, dist, rate, arr, pref, zone, poi, hist_s = row
            bins[bid] = {
                "id": bid,
                "lat": lat,
                "lon": lon,
                "fill": fill,
                "hour": hr,
                "distance_cm": dist,
                "rate": rate,
                "arrondissement": arr or "",
                "prefecture": pref or "",
                "zone": zone or "",
                "poi_label": poi or "",
                "history": [tuple(x) for x in json.loads(hist_s or "[]")],
            }
        profiles = {}
        for bid, how, s_rate, cnt in conn.execute(
            "SELECT bin_id, hour_of_week, sum_rate, cnt FROM hourly_stats"
        ).fetchall():
            if cnt > 0:
                profiles.setdefault(bid, {})[how] = s_rate / cnt
        total_readings = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        return state, control, bins, profiles, total_readings


def save_batch(state, control, updated_bins, reading_rows, stat_deltas):
    """Persist a batch of bin updates, time-series readings, and hourly stats."""
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            [
                ("hour", str(state["hour"])),
                ("paused", "1" if control["paused"] else "0"),
                ("generation", str(control["generation"])),
            ],
        )
        if updated_bins:
            conn.executemany(
                "INSERT OR REPLACE INTO bins "
                "(id, lat, lon, fill, hour, distance_cm, rate, arrondissement, prefecture, zone, poi_label, history_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        b["id"], b["lat"], b["lon"], b["fill"], b["hour"],
                        b["distance_cm"], b["rate"], b.get("arrondissement", ""),
                        b.get("prefecture", ""), b.get("zone", ""), b.get("poi_label", ""),
                        json.dumps(b["history"]),
                    )
                    for b in updated_bins
                ],
            )
        if reading_rows:
            conn.executemany(
                "INSERT INTO readings (bin_id, sim_hour, hour_of_week, fill) VALUES (?, ?, ?, ?)",
                reading_rows,
            )
        if stat_deltas:
            conn.executemany(
                "INSERT INTO hourly_stats (bin_id, hour_of_week, sum_rate, cnt) VALUES (?, ?, ?, 1) "
                "ON CONFLICT(bin_id, hour_of_week) DO UPDATE SET "
                "sum_rate = sum_rate + excluded.sum_rate, cnt = cnt + 1",
                stat_deltas,
            )
        conn.commit()


def save_control(control):
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            [
                ("paused", "1" if control["paused"] else "0"),
                ("generation", str(control["generation"])),
            ],
        )
        conn.commit()


def reset_all(control):
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM bins")
        conn.execute("DELETE FROM readings")
        conn.execute("DELETE FROM hourly_stats")
        conn.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            [
                ("hour", "0"),
                ("paused", "1" if control["paused"] else "0"),
                ("generation", str(control["generation"])),
            ],
        )
        conn.commit()


def get_stats_summary():
    with _lock:
        conn = _get_conn()
        readings_count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        learned_bins = conn.execute("SELECT COUNT(DISTINCT bin_id) FROM hourly_stats").fetchone()[0]
        return {"readings_count": readings_count, "learned_bins": learned_bins}
