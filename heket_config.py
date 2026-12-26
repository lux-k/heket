# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import os
from pathlib import Path
from dotenv import load_dotenv, set_key, unset_key
import turtlepond.storage
import json
import heket_common

VERSION = 0.27

load_dotenv()

DATA_DIR = None

# docker envs default to /data otherwise expect a directory in path
if Path("/.dockerenv").exists():
    DATA_DIR = "/data"
else:
    DATA_DIR = "data"

# you can override the defaults with this env variable
DATA_DIR = os.getenv("HEKET_DATA_DIR", DATA_DIR)
OVERRIDE_DIR = os.getenv("HEKET_OVERRIDE_DIR", os.path.join(DATA_DIR, "override"))
CONFIG_FILE = os.path.join(DATA_DIR, "heket.config")

LAST_MIGRATED_VERSION = None

# these runtime values are reloadable
MODEL_FILE = None
MODEL_LEVEL = None
SAMPLE_RATE = 0
SEGMENT_TIME = 0.0
SLICE_TIME = 0.0

CONF_STRONG = None
CONF_IFFY_MIN = None
CONF_IFFY_MAX = None

WEATHER_PROVIDER = None
WEATHER_UNITS = None
NOTIFICATION_PROVIDER = None

BOUT_MIN_CLIPS = None
BOUT_MAX_SILENT = None


RTSP_URL = None
LAT = None
LON = None

# the rest of these values require a restart
DB_FILE = os.path.join(DATA_DIR, "results.db")
CUSTOM_MODEL_DIR = os.path.join(DATA_DIR, "custom_models")
ALERT_FILE = os.path.join(DATA_DIR, "alerts.txt")

REC_DIR = os.getenv("HEKET_REC_DIR", os.path.join(DATA_DIR, "recordings"))
IN_DIR = os.path.join(REC_DIR, "unprocessed")
OUT_DIR = os.path.join(REC_DIR, "processed")
LABELED_DIR = os.path.join(REC_DIR, "labeled")
CONTRIB_DIR = os.path.join(REC_DIR, "contrib")
UPLOAD_DIR = os.path.join(REC_DIR, "uploads")
ARCHIVE_DIR = os.path.join(DATA_DIR, "archive")
CACHE_DIR = os.path.join(DATA_DIR, "cache")

ARCHIVE = False
BACKUP = False
BACKUP_ENCRYPT = False
BACKUP_ENCRYPT_KEY = None

FILE_FORMAT = "%Y%m%d_%H%M%S.wav"
MODEL_TYPES = ["mfcc_simple","mfcc_deltas","cnn_sg"]
TURTLEPOND_KEY = None
TURTLEPOND = None

CURRENT_STATE = "/dev/shm/heket-current.json"
CRYPTO = None

GITHUB_REPO = "https://github.com/lux-k/heket"

STORAGE_BACKEND = None
STORAGE_CFG = None
STORAGE = None
STORAGE_RCLONE = None
DATA_ACCESS = None

def reload():
    global CONFIG_FILE
    global MODEL_FILE
    global MODEL_LEVEL
    global SAMPLE_RATE
    global SEGMENT_TIME
    global SLICE_TIME

    global CONF_STRONG
    global CONF_IFFY_MIN
    global CONF_IFFY_MAX
    global WEATHER_PROVIDER
    global WEATHER_UNITS
    global NOTIFICATION_PROVIDER
    global BOUT_MIN_CLIPS
    global BOUT_MAX_SILENT

    global TURTLEPOND_KEY
    global TURTLEPOND
    global LAST_MIGRATED_VERSION

    global RTSP_URL
    global LAT
    global LON

    global STORAGE_BACKEND
    global STORAGE_CFG
    global STORAGE
    global STORAGE_RCLONE

    global ARCHIVE
    global BACKUP
    global BACKUP_ENCRYPT
    global BACKUP_ENCRYPT_KEY
    global DATA_ACCESS
    
    load_dotenv(CONFIG_FILE, override=True)

    RTSP_URL = os.getenv("HEKET_RTSP_URL", "")
    LAT = float(os.getenv("HEKET_LAT", 38))
    LON = float(os.getenv("HEKET_LON", 77))

    LAST_MIGRATED_VERSION = float(os.getenv("HEKET_LAST_VERSION", 0.00))
    MODEL_FILE = os.getenv("HEKET_MODEL_FILE", "")
    MODEL_LEVEL = os.getenv("HEKET_MODEL_LEVEL", "cnn_sg")
    SAMPLE_RATE = int(os.getenv("HEKET_SAMPLE_RATE", 16000))
    SEGMENT_TIME = float(os.getenv("HEKET_SEGMENT_TIME", 15))
    SLICE_TIME = float(os.getenv("HEKET_SLICE_TIME", 15))

    CONF_STRONG = float(os.getenv("HEKET_CONF_STRONG", 0.3))
    CONF_IFFY_MIN = float(os.getenv("HEKET_CONF_IFFY_MIN", 0.4))
    CONF_IFFY_MAX = float(os.getenv("HEKET_CONF_IFFY_MAX", 0.8))
    
    WEATHER_PROVIDER = os.getenv("HEKET_WEATHER_PROVIDER", "")
    WEATHER_UNITS = os.getenv("HEKET_WEATHER_UNITS", "imperial")

    BOUT_MIN_CLIPS = int(os.getenv("HEKET_BOUT_MIN_CLIPS", 10))
    BOUT_MAX_SILENT = int(os.getenv("HEKET_BOUT_MAX_SILENT", 600))

    NOTIFICATION_PROVIDER = os.getenv("HEKET_NOTIFICATION_PROVIDER", "")
    
    TURTLEPOND_KEY = os.getenv("HEKET_TURTLEPOND_KEY", "")
    TURTLEPOND = os.getenv("HEKET_TURTLEPOND", "https://turtlepond.us/api/")

    STORAGE_CFG = json.loads(os.getenv("HEKET_STORAGE_CFG", '{"fs": {"base": "' + DATA_DIR + '"}}'))
    STORAGE_BACKEND = next(iter(STORAGE_CFG))
    STORAGE = turtlepond.storage.create(type=STORAGE_BACKEND, configuration=STORAGE_CFG[STORAGE_BACKEND])
    STORAGE_RCLONE = os.getenv("HEKET_STORAGE_RCLONE", "")

    DATA_ACCESS = os.getenv("HEKET_DATA_ACCESS", "False").strip().lower() == "true"

    ARCHIVE = os.getenv("HEKET_ARCHIVE", "False").strip().lower() == "true"
    BACKUP = os.getenv("HEKET_BACKUP", "False").strip().lower() == "true"
    BACKUP_ENCRYPT = os.getenv("HEKET_BACKUP_ENCRYPT", "False").strip().lower() == "true"

    if BACKUP_ENCRYPT:
        key_file = os.path.join(DATA_DIR,"backup_key.txt")
        if not Path(key_file).is_file():
            with open(key_file, "w", encoding="utf-8") as file:
                file.write(heket_common.key_generate())

        if Path(key_file).is_file():
            with open(key_file, "r", encoding="utf-8") as file:
                BACKUP_ENCRYPT_KEY = file.read()

reload()

print("Heket: Frog Call Listener", VERSION)
print()
print("Data:")
print(f"      DB: {DB_FILE}")
print(f"   Model: {MODEL_FILE}")
print(f"ModelLvl: {MODEL_LEVEL}")
print()
print("Recordings:")
print(f" Format: {FILE_FORMAT}")
print(f"     In: {IN_DIR}")
print(f"    Out: {OUT_DIR}")
print(f"Labeled: {LABELED_DIR}")
print("Confidence:")
print(f"   Strong: {CONF_STRONG}")
print(f" Iffy Min: {CONF_IFFY_MIN}")
print(f" Iffy Max: {CONF_IFFY_MAX}")
print(f"  Archive: {ARCHIVE}")

def save_config_value(name, value):
    global CONFIG_FILE
    cf = Path(CONFIG_FILE)
    cf.touch(exist_ok=True)

    set_key(dotenv_path=cf, key_to_set=name, value_to_set=value)

def delete_config_value(name):
    global CONFIG_FILE
    cf = Path(CONFIG_FILE)
    cf.touch(exist_ok=True)

    unset_key(cf,name)

def save_alert(msg = ""):
    global ALERT_FILE
    if msg not in get_alerts():
        with open(ALERT_FILE, "a") as f:
            print(msg, file=f)
            print(msg)
    else:
        print("Dupe alert:", msg)

def get_alerts():
    global ALERT_FILE
    ALERTS = []
    if Path(ALERT_FILE).exists():
        with open(ALERT_FILE, "r") as f:
            for line in f:
                l = line.strip()
                if len(l):
                    ALERTS.append(l)
    return ALERTS

def get_rclone_env():
    global STORAGE
    env = {"RCLONE_CONFIG": "/dev/null", "PATH": os.environ.get("PATH",""), "HOME": os.environ.get("HOME","")}
    env.update(STORAGE.rclone_env(remote_name='HEKET'))
    return env