
import json
import sqlite3
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

import requests

# ============================================================
# CONFIGURATION
# ============================================================

BASE = Path(__file__).resolve().parent
INVENTORY = BASE / "Data" / "global_sensors.json"
ENV_FILE = BASE / ".env"

# SAFE TEST MODE: Do not change until the test is verified.
TEST_MODE = True

TEST_SENSOR_ID = 5354
TEST_START = "2017-01-01T00:00:00Z"
TEST_END = "2017-01-03T00:00:00Z"

if TEST_MODE:
    DATABASE = BASE / "Data" / "openaq_historical_test.db"
else:
    DATABASE = BASE / "Data" / "openaq_historical.db"

API_URL = "https://api.openaq.org/v3/sensors"
API_LIMIT = 1000
REQUEST_DELAY = 0.5
MAX_RETRIES = 5

# ============================================================
# LOAD API KEY
# ============================================================

API_KEY = None

for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
    if line.strip().startswith("OPENAQ_API_KEY="):
        API_KEY = line.split("=", 1)[1].strip().strip('"').strip("'")
        break

if not API_KEY:
    raise RuntimeError("OPENAQ_API_KEY not found or empty in .env")

# ============================================================
# LOAD SENSOR INVENTORY
# ============================================================

inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
all_sensors = inventory["sensors"]

if TEST_MODE:
    sensors = [
        s for s in all_sensors
        if s["sensor_id"] == TEST_SENSOR_ID
    ]

    if len(sensors) != 1:
        raise RuntimeError(
            f"Expected exactly one sensor {TEST_SENSOR_ID}, "
            f"found {len(sensors)}"
        )
else:
    sensors = all_sensors

# ============================================================
# DATABASE SETUP
# ============================================================

DATABASE.parent.mkdir(parents=True, exist_ok=True)

conn = sqlite3.connect(DATABASE)
conn.execute("PRAGMA journal_mode=WAL")

conn.executescript("""
CREATE TABLE IF NOT EXISTS sensors (
    sensor_id INTEGER PRIMARY KEY,
    country_code TEXT,
    country_name TEXT,
    location_id INTEGER,
    location_name TEXT,
    latitude REAL,
    longitude REAL,
    parameter TEXT,
    units TEXT,
    first_utc TEXT,
    last_utc TEXT
);

CREATE TABLE IF NOT EXISTS readings (
    sensor_id INTEGER NOT NULL,
    period_from TEXT NOT NULL,
    period_to TEXT NOT NULL,
    value REAL,
    parameter TEXT,
    units TEXT,
    coverage_json TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (sensor_id, period_from, period_to)
);

CREATE TABLE IF NOT EXISTS sensor_progress (
    sensor_id INTEGER PRIMARY KEY,
    next_page INTEGER DEFAULT 1,
    status TEXT DEFAULT 'pending',
    records_saved INTEGER DEFAULT 0,
    last_error TEXT,
    updated_utc TEXT
);
""")

conn.commit()

# ============================================================
# API SESSION
# ============================================================

session = requests.Session()

session.headers.update({
    "X-API-Key": API_KEY,
    "Accept": "application/json"
})


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def parse_utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ============================================================
# API REQUEST WITH RETRIES
# ============================================================

def request_page(sensor_id, params):

    url = f"{API_URL}/{sensor_id}/hours"

    for attempt in range(MAX_RETRIES):

        try:
            response = session.get(
                url,
                params=params,
                timeout=60
            )

            if response.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(
                    f"Temporary HTTP {response.status_code}"
                )

            response.raise_for_status()

            return response.json()

        except requests.RequestException as error:

            if attempt == MAX_RETRIES - 1:
                raise error

            wait = min(2 ** attempt, 30)

            print(
                f"  Request failed. Retry "
                f"{attempt + 1}/{MAX_RETRIES} in {wait}s"
            )

            time.sleep(wait)


# ============================================================
# SAVE SENSOR METADATA
# ============================================================

def save_sensor_metadata(sensor):

    conn.execute("""
        INSERT OR REPLACE INTO sensors (
            sensor_id,
            country_code,
            country_name,
            location_id,
            location_name,
            latitude,
            longitude,
            parameter,
            units,
            first_utc,
            last_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        sensor["sensor_id"],
        sensor.get("country_code"),
        sensor.get("country_name"),
        sensor.get("location_id"),
        sensor.get("location_name"),
        sensor.get("latitude"),
        sensor.get("longitude"),
        sensor.get("parameter"),
        sensor.get("units"),
        sensor.get("sensor_first_utc"),
        sensor.get("sensor_last_utc")
    ))

    conn.commit()


# ============================================================
# COLLECT ONE SENSOR
# ============================================================

def collect_sensor(sensor):

    sensor_id = sensor["sensor_id"]

    save_sensor_metadata(sensor)

    # Test dates or actual sensor coverage dates.
    if TEST_MODE:

        start = parse_utc(TEST_START)
        end = parse_utc(TEST_END)

    else:

        first = sensor.get("sensor_first_utc")
        last = sensor.get("sensor_last_utc")

        if not first or not last:

            conn.execute("""
                INSERT INTO sensor_progress (
                    sensor_id, status, last_error, updated_utc
                )
                VALUES (?, 'skipped_unknown_dates', NULL, ?)
                ON CONFLICT(sensor_id) DO UPDATE SET
                    status='skipped_unknown_dates',
                    updated_utc=excluded.updated_utc
            """, (sensor_id, now_utc()))

            conn.commit()

            return "skipped", 0

        start = parse_utc(first)
        end = parse_utc(last) + timedelta(hours=1)

    # Check existing progress.
    progress = conn.execute("""
        SELECT next_page, status
        FROM sensor_progress
        WHERE sensor_id = ?
    """, (sensor_id,)).fetchone()

    if progress and progress[1] in ("complete", "no_data"):
        print("  Sensor already completed. Skipping.")
        return progress[1], 0

    page = progress[0] if progress else 1

    conn.execute("""
        INSERT OR IGNORE INTO sensor_progress (
            sensor_id,
            next_page,
            status,
            updated_utc
        )
        VALUES (?, 1, 'pending', ?)
    """, (sensor_id, now_utc()))

    conn.commit()

    total_saved = 0

    # ========================================================
    # PAGINATION
    # ========================================================

    while True:

        params = {
            "datetime_from": start.isoformat().replace("+00:00", "Z"),
            "datetime_to": end.isoformat().replace("+00:00", "Z"),
            "limit": API_LIMIT,
            "page": page
        }

        data = request_page(sensor_id, params)

        records = data.get("results", [])

        if not records:

            existing_count = conn.execute("""
                SELECT COUNT(*)
                FROM readings
                WHERE sensor_id = ?
            """, (sensor_id,)).fetchone()[0]

            status = "complete" if existing_count else "no_data"

            conn.execute("""
                UPDATE sensor_progress
                SET status = ?, updated_utc = ?
                WHERE sensor_id = ?
            """, (status, now_utc(), sensor_id))

            conn.commit()

            return status, total_saved

        page_saved = 0

        # ====================================================
        # SAVE RECORDS
        # ====================================================

        for record in records:

            period = record.get("period") or {}

            start_time = (
                period.get("datetimeFrom") or {}
            ).get("utc")

            end_time = (
                period.get("datetimeTo") or {}
            ).get("utc")

            if not start_time or not end_time:
                continue

            parameter = record.get("parameter") or {}

            cursor = conn.execute("""
                INSERT OR IGNORE INTO readings (
                    sensor_id,
                    period_from,
                    period_to,
                    value,
                    parameter,
                    units,
                    coverage_json,
                    raw_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                sensor_id,
                start_time,
                end_time,
                record.get("value"),
                parameter.get(
                    "name",
                    sensor.get("parameter")
                ),
                parameter.get(
                    "units",
                    sensor.get("units")
                ),
                json.dumps(record.get("coverage")),
                json.dumps(record, ensure_ascii=False)
            ))

            page_saved += cursor.rowcount

        total_saved += page_saved

        # ====================================================
        # SAVE CHECKPOINT
        # ====================================================

        next_page = page + 1

        conn.execute("""
            UPDATE sensor_progress
            SET next_page = ?,
                records_saved = records_saved + ?,
                status = 'in_progress',
                last_error = NULL,
                updated_utc = ?
            WHERE sensor_id = ?
        """, (
            next_page,
            page_saved,
            now_utc(),
            sensor_id
        ))

        conn.commit()

        print(
            f"  Sensor {sensor_id} | "
            f"Page {page} | "
            f"Received {len(records)} | "
            f"New records saved {page_saved}"
        )

        if len(records) < API_LIMIT:

            conn.execute("""
                UPDATE sensor_progress
                SET status = 'complete',
                    updated_utc = ?
                WHERE sensor_id = ?
            """, (now_utc(), sensor_id))

            conn.commit()

            return "complete", total_saved

        page = next_page

        time.sleep(REQUEST_DELAY)


# ============================================================
# MAIN COLLECTION
# ============================================================

print("\n========================================")
print("       OPENAQ HISTORICAL COLLECTOR")
print("========================================")

print("TEST MODE:", TEST_MODE)
print("Sensors selected:", len(sensors))
print("Database:", DATABASE)

if TEST_MODE:
    print("Test sensor:", TEST_SENSOR_ID)
    print("Test start:", TEST_START)
    print("Test end:", TEST_END)

print()

summary = {
    "complete": 0,
    "no_data": 0,
    "skipped": 0,
    "failed": 0
}

for index, sensor in enumerate(sensors, start=1):

    sensor_id = sensor["sensor_id"]
    parameter = sensor.get("parameter", "unknown")
    location = sensor.get("location_name", "unknown")

    print(
        f"\n[{index}/{len(sensors)}] "
        f"{location} | {parameter} | Sensor {sensor_id}"
    )

    try:

        status, saved = collect_sensor(sensor)

        if status in ("complete", "no_data"):
            summary[status] += 1
        elif status == "skipped":
            summary["skipped"] += 1

        print(
            f"  Result: {status} | "
            f"New records saved: {saved}"
        )

    except Exception as error:

        summary["failed"] += 1

        conn.execute("""
            INSERT INTO sensor_progress (
                sensor_id,
                next_page,
                status,
                last_error,
                updated_utc
            )
            VALUES (?, 1, 'failed', ?, ?)
            ON CONFLICT(sensor_id) DO UPDATE SET
                status = 'failed',
                last_error = excluded.last_error,
                updated_utc = excluded.updated_utc
        """, (
            sensor_id,
            str(error)[:1000],
            now_utc()
        ))

        conn.commit()

        print("  FAILED:", str(error)[:300])

    time.sleep(REQUEST_DELAY)


# ============================================================
# FINAL SUMMARY
# ============================================================

total_readings = conn.execute("""
    SELECT COUNT(*) FROM readings
""").fetchone()[0]

sensor_readings = conn.execute("""
    SELECT COUNT(*)
    FROM readings
    WHERE sensor_id = ?
""", (TEST_SENSOR_ID,)).fetchone()[0] if TEST_MODE else None

print("\n========================================")
print("          COLLECTION SUMMARY")
print("========================================")

print("Completed:", summary["complete"])
print("No data:", summary["no_data"])
print("Skipped:", summary["skipped"])
print("Failed:", summary["failed"])

print("Total unique readings:", total_readings)

if TEST_MODE:
    print("Test sensor readings:", sensor_readings)

print("Database:", DATABASE)
print("========================================")

conn.close()
