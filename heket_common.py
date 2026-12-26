# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import math
import shutil
import os
import heket_config
import sqlite3
import random
import requests
import subprocess
from pathlib import Path
import sys
import importlib.util

def delete_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass  # already gone, no big deal
    except Exception as e:
        print(f"Error deleting {path}: {e}")

def move_file(src, dst):
    try:
        shutil.move(src, dst)
    except Exception as e:
        print(f"Error moving {src} → {dst}: {e}")

def get_db():
    db = sqlite3.connect(heket_config.DB_FILE)
    db.execute("PRAGMA foreign_keys = ON")
    return db

def ensure_column(conn, table, column, col_type):
    cur = conn.cursor()

    # Get existing columns
    cur.execute(f"PRAGMA table_info({table})")
    cols = [row[1] for row in cur.fetchall()]  # row[1] = column name

    if column not in cols:
        print(f"Adding column {column} to {table}")
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
    else:
        print(f"Column {column} already exists")

def db_setup():
    CONN = get_db()
    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        detection_id integer,
        recorded TEXT
    )
    """)
    
    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS detections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recorded_ts int,
        processed_ts int,
        species TEXT,
        confidence REAL,
        file TEXT,
        labeled TEXT,
        curated integer,
        weather_id integer,
        bout_id integer,
        duration real,
        sample_rate integer,
        model_id integer,
        source_id integer
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS detection_slices (
        slice_id INTEGER PRIMARY KEY AUTOINCREMENT,
        detection_id integer,
        prediction TEXT,
        confidence REAL,
        labeled TEXT,
        curated integer,
        offset real,
        duration real,
        bout_id int
        )
    """)

    CONN.cursor().execute("""CREATE INDEX if not exists idx_detection_slices_detection_id ON detection_slices(detection_id)""")

    CONN.cursor().execute("""CREATE INDEX IF NOT EXISTS idx_detections_source_processed ON detections(source_id, processed_ts)""")

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS weather (
        weather_id INTEGER PRIMARY KEY AUTOINCREMENT,
        recorded TEXT,
        temp_c REAL,
        humidity real,
        pressure_mb REAL,
        rain_rate_mm integer
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS bouts (
        bout_id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT,
        start_detection_id integer,
        end_detection_id integer,
        start_ts int,
        end_ts int,
        conf_min real,
        conf_max real,
        conf_avg real,
        clips integer,
        notes text
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS class_metadata (
        class_id INTEGER PRIMARY KEY AUTOINCREMENT,
        label_name TEXT,
        latin_name TEXT,
        common_name TEXT,
        notes text,
        target integer not null default 0
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS detection_shares (
        share_id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT,
        provider_id text,
        shared text,
        share_ts int
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS models (
        model_id INTEGER PRIMARY KEY AUTOINCREMENT,
        global_id TEXT,
        parameters text,
        added_ts int
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS sites (
        site_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS sources (
        source_id INTEGER PRIMARY KEY AUTOINCREMENT,
        type text,
        name text,
        enabled int,
        lat real,
        lon real,
        config text,
        updated_ts int,
        retention_days int,
        site_id INTEGER DEFAULT NULL,

        FOREIGN KEY (site_id)
            REFERENCES sites(site_id)
            ON DELETE set null        
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS pam_imports (
        pam_import_id INTEGER PRIMARY KEY AUTOINCREMENT,
        serial text,
        file_ts int,
        import_ts int,
        ext_id int,
        pam_id int
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE if not exists metrics (
        metric_id INTEGER PRIMARY KEY autoincrement,
        metric TEXT NOT NULL,
        method TEXT NOT NULL,
        version TEXT NOT NULL,

        UNIQUE (metric_id, metric, method, version)
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE if not exists detection_metrics (
        detection_metric_id INTEGER PRIMARY KEY autoincrement,
        detection_id INTEGER NOT NULL,
        metric_id int not null,
        score REAL NOT NULL,
        calculated_ts int,

        FOREIGN KEY (detection_id)
            REFERENCES detections(id)
            ON DELETE CASCADE,

        FOREIGN KEY (metric_id)
            REFERENCES metrics(metric_id)
            
        UNIQUE (detection_id, metric_id)
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS record_definitions (
        record_def_id INTEGER PRIMARY KEY AUTOINCREMENT,
		name text not null,
        version text not null,
		definition text not null,
		created_ts int not null,
		active int not null,
        scope text not null,
        jmes_succinct text not null
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS records (
        record_id INTEGER PRIMARY KEY AUTOINCREMENT,
		record_def_id int not null,
        observed_ts int not null,
        data text not null,
        created_ts int not null,
        modified_ts int,
        record_type text,
        record_type_id int not null,
		
		FOREIGN KEY (record_def_id)
		REFERENCES record_definitions(record_def_id)
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS app_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """)

    CONN.cursor().execute("""
    CREATE TABLE IF NOT EXISTS class_enrichment (
        class_enrichment_id integer primary key autoincrement,
        label_name TEXT not null,
        source text not null,
        last_update_ts int not null,
        data TEXT NOT NULL,

        unique (label_name, source)
    )
    """)

    CONN.commit()
    CONN.close()

def key_generate():
    key = ""
    
    src = ""
    for i in range(48, 58):
        src += chr(i)

    for i in range(65, 127):
        src += chr(i)
    
    src_len = len(src)
    for i in range(65):
        spot = random.randint(0,src_len - 1)
        key += src[spot:spot + 1]
        
    return key

def test_key():
    try:
        print(heket_config.TURTLEPOND + "device/ping")
        response = requests.get(heket_config.TURTLEPOND + "device/ping", headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})
        
        if response.status_code == 200:
            return True, response.json()
        else:
            return False
    except Exception as e:
        return False

def version_number(version):
    major, minor = str(version).split(".")
    return int(major) * 100 + int(minor)

def migrate_versions():
    print("Heket migration level was at version", heket_config.LAST_MIGRATED_VERSION)
    print("Heket software is at version", heket_config.VERSION)

    if heket_config.LAST_MIGRATED_VERSION == 0.00:
        print("This Heket has no saved version information. Assuming fresh install.")
        heket_config.save_config_value("HEKET_LAST_VERSION",str(heket_config.VERSION))
    else:
        if heket_config.VERSION != heket_config.LAST_MIGRATED_VERSION:
            print("Searching for migration scripts...")
            start_version = version_number(heket_config.LAST_MIGRATED_VERSION)
            end_version = version_number(heket_config.VERSION)

            for i in range(start_version, end_version):
                start = f"{i / 100:.2f}"
                stop = f"{(i + 1) / 100:.2f}"

                file = f"migration/{start}_to_{stop}.py"

                if Path(file).exists():
                    print("Execute", file)
                    #this will stop the processing if errors are encountered
                    subprocess.run([sys.executable,file], check=True)
                    #increment the version after each script has executed
                    heket_config.save_config_value("HEKET_LAST_VERSION",stop)

            #and if we finish all, update to the current version
            heket_config.save_config_value("HEKET_LAST_VERSION",str(heket_config.VERSION))
        else:
            print("No migration necessary.")

def specs_to_directory(base_folder=None, label=None, duration=None):
    folder = str(duration).replace(".", "_") + "s"
    if base_folder is None:
        base_folder = heket_config.LABELED_DIR

    dest_path = os.path.join(base_folder, label, folder)
    return dest_path

def slice_to_filename(label=None, file=None, duration=None, offset=None):
    base = Path(file).stem
    ext = Path(file).suffix
    dur = str(offset).replace(".", "_")
    folder = str(duration).replace(".", "_") + "s"
    dest_path = specs_to_directory(label=label, duration=duration)
    return os.path.join(dest_path, base + f"_{dur}" + ext), dest_path

def labels_get():
    return sorted([p.name for p in Path(heket_config.LABELED_DIR).iterdir() if p.is_dir()])

def sites_get():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("select site_id, name from sites")
    arr = []
    for r in cur.fetchall():
        arr.append( {"site_id": r[0], "name": r[1]} )

    return arr

def kill_proc(proc):
    if proc and proc.poll() is None:
        proc.terminate()

        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait() 

def load_override(filename):
    path = Path(heket_config.OVERRIDE_DIR) / filename

    if not path.is_file():
        return None

    spec = importlib.util.spec_from_file_location(
        f"heket_override_{path.stem}", path
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module

def obscure_gps_coordinate(coordinate=None, max_precision=1):
    if coordinate is None:
        return None

    try:
        c = float(coordinate)
        if not math.isfinite(c):
            return None
        return round(c, max_precision)
    except (ValueError, TypeError, OverflowError):
        return None

def get_key(key):
    CONN = get_db()
    curr = CONN.cursor()
    curr.execute("select value from app_state where key = ?", [key])
    row = curr.fetchone()
    if row is not None:
        return row[0]
    else:
        return None

def set_key(key, value):
    CONN = get_db()
    curr = CONN.cursor()
    curr.execute("INSERT INTO app_state (key, value) vALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", [key,str(value)])
    CONN.commit()