# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import requests
import os
import time
import subprocess
import sqlite3
import librosa
import numpy as np
from datetime import datetime, timedelta
import joblib
import shutil
import sys
import signal
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import requests
import json
import threading
from flask import Flask, send_file, send_from_directory, request, redirect, url_for, flash, get_flashed_messages, session, Response
import math
import re
import shlex
import pyzipper

# ==== CONFIG ====
import heket_config
import heket_common
import heket_classifier
import heket_dsp

heket_common.migrate_versions()

import turtlepond.dates

with open(os.path.join(heket_config.DATA_DIR, "heket.pid"), "w") as f:
    f.write(str(os.getpid()))

reload_flag = False

def handle_reload(signum, frame):
    global reload_flag
    reload_flag = True

signal.signal(signal.SIGUSR1, handle_reload)

weather = None

AUDIO_CHECK = 50

os.makedirs(heket_config.DATA_DIR, exist_ok=True)
os.makedirs(heket_config.IN_DIR, exist_ok=True)
os.makedirs(heket_config.OUT_DIR, exist_ok=True)
os.makedirs(heket_config.LABELED_DIR, exist_ok=True)

heket_common.db_setup()

conn = heket_common.get_db()
cur = conn.cursor()

# ==== LOAD MODEL ====
model = heket_classifier.load_model_from_file(heket_config.MODEL_FILE)
dsp = heket_dsp.create_dsp()

def register_model(model):
    if model.meta_data is not None and "uuid" in model.meta_data:
        cur.execute("select model_id from models where global_id = ?", [model.meta_data["uuid"]])
        row = cur.fetchone()
        if row is None:
            cur.execute("insert into models (global_id, parameters, added_ts) values (?,?,?)", [model.meta_data["uuid"],json.dumps(model.meta_data),turtlepond.dates.get_epoch()])
            conn.commit()
            return cur.lastrowid
        else:
            return row[0]
    else:
        return None

MODEL_ID = register_model(model)
SOURCE_CFGS = {}
METRIC_CACHE = {}
BACKUP_THREAD = None
BACKUP_THREAD_LOCK = threading.Lock()

def get_metric_id(metric, method, version):
    global METRIC_CACHE
    key = f"{metric}\t{method}\t{version}"
    if key not in METRIC_CACHE:
        cur.execute("select metric_id from metrics where metric = ? and method = ? and version = ?", [metric, method, version])
        row = cur.fetchone()
        if row is not None:
            METRIC_CACHE[key] = {"metric_id": row[0]}
        else:
            cur.execute("insert into metrics (metric, method, version) values (?,?,?)", [metric, method, version])
            conn.commit()
            METRIC_CACHE[key] = {"metric_id": cur.lastrowid}

    return METRIC_CACHE[key]

def update_weather():
    global weather
    if heket_config.WEATHER_PROVIDER is None or heket_config.WEATHER_PROVIDER == "":
        weather = None
    else:
        if weather is None:
            weather = {}
            
        try:
            weather["last_update"] = int(time.time())
            #configure this as an option, eventually
            weather["update_after"] = weather["last_update"] + 300
            response = requests.get(heket_config.WEATHER_PROVIDER)
            cur_weather = response.json()
            
            cur.execute("""INSERT INTO weather (recorded, temp_c, humidity, pressure_mb, rain_rate_mm) VALUES (?, ?, ?, ?, ?)""",
            [   cur_weather["observations"][0]["obsTimeUtc"],
                cur_weather["observations"][0]["metric"]["temp"],
                cur_weather["observations"][0]["humidity"],
                cur_weather["observations"][0]["metric"]["pressure"],
                cur_weather["observations"][0]["metric"]["precipRate"],
            ])
            weather["id"] = cur.lastrowid
            conn.commit()
            print("Weather updated")
        except Exception as e:
            print(f"An unexpected weather error occurred: {e}")
            weather["id"] = None
            
def reload_config():
    global model
    global reload_flag
    global weather
    global SOURCE_CFGS

    print("Reloading config")
    m1 = heket_config.MODEL_FILE
    
    heket_config.reload()

    if m1 != heket_config.MODEL_FILE:
        model = heket_classifier.load_model_from_file(heket_config.MODEL_FILE)
        print(f"Changed from model file {m1} to {heket_config.MODEL_FILE}")

    reload_flag = False
    weather = None
    update_weather()

    conn = heket_common.get_db()
    cur = conn.cursor()
    #pam is exluded because they're devices created from
    #external recordings
    cur.execute("""select source_id, config, updated_ts from sources where enabled = ? and type not in ('pam')""", [1])
    #cur.execute("""select source_id, config, updated_ts from sources where source_id = ? and type not in ('pam')""", [4])

    NEW_CFG = {}

    rows = cur.fetchall()
    if len(rows) == 0:
        print("No sources found")
    else:
        for r in rows:
            NEW_CFG[r[0]] = json.loads(r[1])
            NEW_CFG[r[0]]["updated_ts"] = r[2]
            NEW_CFG[r[0]]["bouts"] = {}
            NEW_CFG[r[0]]["status"] = "unknown"

    for s in SOURCE_CFGS:
        if s not in NEW_CFG:
            #this cfg was removed or disabled
            if SOURCE_CFGS[s].get("subprocess", None) is not None:
                #and it's running...
                print("Terminate acq source", s)
                heket_common.kill_proc( SOURCE_CFGS[s]["subprocess"] )
        else:
            #it's in both... 
            #copy the process info
            NEW_CFG[s]["subprocess"] = SOURCE_CFGS[s]["subprocess"]
            NEW_CFG[s]["bouts"] = SOURCE_CFGS[s]["bouts"]
            NEW_CFG[s]["status"] = SOURCE_CFGS[s]["status"]
            if SOURCE_CFGS[s]["updated_ts"] != NEW_CFG[s]["updated_ts"]:
                #but an update occurred... terminate it.
                print("Terminate acq source", s)
                heket_common.kill_proc( SOURCE_CFGS[s]["subprocess"] )

    #overwrite the cfgs
    SOURCE_CFGS = NEW_CFG

    #newly added or updated cfgs will be auto-started

reload_config()

def load_audio(file):
    global AUDIO_CHECK
    y, sr = librosa.load(file, sr=model.sample_rate)
    AUDIO_CHECK += 1
    if AUDIO_CHECK >= 50:
        if np.mean(np.abs(y)) < 0.001:
            heket_config.save_alert("⚠️ Audio likely missing or silent")
        AUDIO_CHECK = 0

    return y, sr

def ts_from_string(date):
    return datetime.strptime(date, heket_config.FILE_FORMAT).replace(tzinfo=turtlepond.dates.HOST_TZ)

def process_file_name(path):
    p = Path(path)
    name = p.stem
    match = re.search(r"^(\d+)_", name)
    if match:
        source_id = match.group(1)
    print(name)
    name = name.replace(match.group(0),"",1)

    return int(source_id), ts_from_string(name + p.suffix)

def process_file(path):
    global weather
    global MODEL_ID
    global SOURCE_CFGS
    try:
        #this is the complete audio segment
        y, sr = load_audio(path)

        slice_samples = round(model.slice_time * sr)

        results = []

        for start_sample in range(0, len(y), slice_samples):
            end_sample = start_sample + slice_samples
            audio_slice = y[start_sample:end_sample]

            if len(audio_slice) == 0 or len(audio_slice) < slice_samples * .5:
                continue

            features = model.extract_features_from_audio(audio_slice, sr)
            prediction, confidence = model.predict(features)

            #for slices with low confidence... see if they are "interesting"
            #it's a model specific test for things that don't seem to fit other things but nonetheless
            #may be important
            if confidence <= heket_config.CONF_IFFY_MAX:
                interesting = dsp.calculate_interestingness(audio_slice=audio_slice,sr=sr)
            else:
                interesting = None

            results.append({
                "offset": start_sample / sr,
                "duration": round(librosa.get_duration(y=audio_slice, sr=sr),2), #was model.slice_time but
                "duration": model.slice_time, 
                "prediction": prediction,
                "confidence": confidence,
                "interesting": interesting
            })


        #TODO: remove this when the columns go
        prediction = results[0]["prediction"]
        confidence = results[0]["confidence"]

        if True:
            source_id, ts = process_file_name(path)
            weather_id = None
            #source cfgs excludes PAM devices and devices never appear as a source
            #this SHOULd limit things to live sources
            if weather is not None and source_id in SOURCE_CFGS:
                weather_id = weather["id"]

            cur.execute("""INSERT INTO detections (recorded_ts, processed_ts, species, confidence, file, weather_id, duration, sample_rate, model_id, source_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,?)""",
                         [turtlepond.dates.datetime_to_epoch(ts), turtlepond.dates.get_epoch(), prediction, confidence, os.path.basename(path), weather_id, round(librosa.get_duration(y=y, sr=sr),2), sr, MODEL_ID, source_id])
            detection_id = cur.lastrowid

            interesting = None
            for res in results:
                bout_id = bout_get(source_id=source_id,label=prediction,detection_id=detection_id,confidence=res["confidence"])
                cur.execute("""INSERT INTO detection_slices (detection_id, offset, duration, prediction, confidence, bout_id) VALUES (?, ?, ?, ?, ?, ?)""",
                            [detection_id, res["offset"], res["duration"], res["prediction"], res["confidence"], bout_id])
                bout_notate(source_id=source_id, label=res["prediction"],confidence=res["confidence"],detection_id=detection_id)

                if "interesting" in res and interesting is None:
                    interesting = res["interesting"]
                elif "interesting" in res and interesting is not None and res["interesting"]["score"] > interesting["score"]:
                    interesting["score"] = res["interesting"]["score"]

            if interesting is not None:
                cur.execute("insert into detection_metrics (detection_id, metric_id, score, calculated_ts) values (?,?,?,?)",
                             [detection_id, get_metric_id(interesting["metric"], interesting["method"], interesting["version"])["metric_id"], interesting["score"],turtlepond.dates.get_epoch()])
                print("Added interesting score of ", interesting)

            conn.commit()

            notify_web(topic="soundscape", data={"label": prediction, "confidence": confidence, "detection_id": detection_id})
#            notify_web(topic="notification", data={"message": "This is a test message"})
            
            heket_common.move_file(path, os.path.join(heket_config.OUT_DIR, os.path.basename(path)))

        print(f"{path} | {prediction} ({confidence:.2f})")

    except Exception as e:
        print(f"Error processing {path}: {e}")
        
        heket_common.delete_file(path)

def cache_targets():
    cur.execute("""select label_name from class_metadata where target = ?""",[1])
    rows = cur.fetchall()

    results = []
    for r in rows:
        results.append(r[0])

    return results

def bout_get(source_id, label, detection_id, confidence):
    global SOURCE_CFGS

    if source_id not in SOURCE_CFGS:
        return None

    # the detection at least has to be strong
    if confidence < heket_config.CONF_STRONG:
        return None

    bouts = SOURCE_CFGS[source_id]["bouts"]
    global TARGET_LABELS

    if not label in TARGET_LABELS:
        #not a target, no bout
        return None
    else:
        # its a frog.. see if a bout exists
        # close if necessary
        bout_close(source_id, label)
            
        if label in bouts:
            bout_increment(source_id, label, detection_id)
            return bouts[label]["bout_id"] #may be none or a number
        else:
            #new bout completely
            #bouts[species] = {"start_id": None, "start_time": datetime.now().isoformat(), "detections": 0, "last_time": time.time(), "bout_id": None, "end_time": datetime.now().isoformat(), "conf_min": None, "conf_max": None, "conf_total": 0}
            bouts[label] = {"start_id": None, "start_time": turtlepond.dates.get_epoch(), "detections": 0, "last_time": time.time(), "bout_id": None,
                               "end_time": turtlepond.dates.get_epoch(), "conf_min": None, "conf_max": None, "conf_total": 0, "last_id": 0, "clips": 0}
            bout_increment(source_id, label, detection_id)
        
        return bouts[label]["bout_id"]

def bout_increment(source_id, label, detection_id):
    global SOURCE_CFGS
    bouts = SOURCE_CFGS[source_id]["bouts"]

    if label in bouts: #don't have to check the time because it would've been closed already
        #if bouts[label]["
        if bouts[label]["last_id"] != detection_id:
            bouts[label]["last_id"] = detection_id
            bouts[label]["detections"] += 1
            if bouts[label]["bout_id"] is None and bouts[label]["detections"] >= heket_config.BOUT_MIN_CLIPS:
                bout_open(source_id,label)

def bout_notify(msg):
    if heket_config.NOTIFICATION_PROVIDER is not None and len(heket_config.NOTIFICATION_PROVIDER) > 0:
        o = urlsplit(heket_config.NOTIFICATION_PROVIDER)
        if o.scheme == "pushover":
            conf = parse_qs(o.netloc)
            if "url" not in conf:
                conf["url"] = "https://api.pushover.net/1/messages.json"
            try:
                params = {"token": conf["token"], "user": conf["user"], "message": msg}
                r = requests.post(conf["url"], json=params)
                print("posted " + msg + " to pushover")
            except Exception as e:
                print("posting to pushover failed - " + str(e))
    
def bout_open(source_id, label):
    global SOURCE_CFGS
    bouts = SOURCE_CFGS[source_id]["bouts"]

    print(label, "calling bout has begun")
    bout_notify("🐸 " + label + " calling bout started")
    cur.execute("""INSERT INTO bouts (label, start_detection_id, start_ts) values (?,?,?)""", [label, bouts[label]["start_id"], bouts[label]["start_time"]])
    bouts[label]["bout_id"] = cur.lastrowid
    
    #back fill the first couple detections that had an empty bout id
    cur.execute("""update detection_slices set bout_id = ? where prediction = ? and detection_id >= ? and detection_id <= ? and bout_id is null""", [bouts[label]["bout_id"], label, bouts[label]["start_id"], bouts[label]["last_id"]])
    conn.commit()

def bout_clean_orphan():
    # clean up dangling bouts

    cur.execute("""select bout_id from bouts where end_detection_id is null""")
    rows = cur.fetchall()
    count = 0
    for row in rows:
        #we have the bout_id of a dangling bout now
        cur.execute("""select max(d.id), max(d.recorded_ts), min(ds.confidence), max(ds.confidence), avg(ds.confidence), count(distinct d.id), ds.bout_id, d.source_id from 
            detections d join detection_slices ds on d.id = ds.detection_id where ds.bout_id = ?""", [ row[0], row[1] ])
        vals = cur.fetchall()
        if len(vals) > 0:
            cur.execute("""update bouts set end_detection_id = ?, end_ts = ?, conf_min = ?, conf_max = ?, conf_avg = ?, clips = ? where bout_id = ? and source_id = ?""", vals[0])
            count += 1
    
    conn.commit()
    print("Cleaned up", count, "dangling bouts")
    
def bout_close(source_id, label, force=False):
    global SOURCE_CFGS
    bouts = SOURCE_CFGS[source_id]["bouts"]
    
    # if its in there AND it has gone silent...
    if label in bouts and (force or (bouts[label]["last_time"] + heket_config.BOUT_MAX_SILENT) <= time.time()):
        #save the bout info if present
        if bouts[label]["bout_id"] is not None:
            print(label, "calling bout has ended")
            cur.execute("""update bouts set end_detection_id = ?, end_ts = ?, conf_min = ?, conf_max = ?, conf_avg = ?, clips = ? where bout_id = ?""",
                [bouts[label]["last_id"], bouts[label]["end_time"], bouts[label]["conf_min"], bouts[label]["conf_max"], bouts[label]["conf_avg"], bouts[label]["detections"], bouts[label]["bout_id"]])
            conn.commit()
        
        #regardless zero out the old bout
        del bouts[label]

def bout_notate(source_id, label, confidence, detection_id):
    global SOURCE_CFGS

    if source_id not in SOURCE_CFGS:
        return
    
    bouts = SOURCE_CFGS[source_id]["bouts"]
    
    if label in bouts:
        if bouts[label]["start_id"] is None:
            bouts[label]["start_id"] = detection_id
        
        bouts[label]["last_id"] = detection_id
        bouts[label]["end_time"] = turtlepond.dates.get_epoch()
        bouts[label]["last_time"] = time.time()
        
        if bouts[label]["conf_min"] is None or confidence < bouts[label]["conf_min"]:
            bouts[label]["conf_min"] = confidence
        
        if bouts[label]["conf_max"] is None or confidence > bouts[label]["conf_max"]:
            bouts[label]["conf_max"] = confidence

        bouts[label]["conf_total"] += confidence
        bouts[label]["clips"] += 1
        bouts[label]["conf_avg"] = bouts[label]["conf_total"] / bouts[label]["clips"]

def notify_web(topic, data):
    try:
        response = requests.post('http://localhost:5000/classifier_message', json={'topic': topic, 'data': data})
    except Exception as e:
        print(f"Error sending notification to web: {e}")

# obsolete
def soundscape_update(label,confidence):
    if False:
        dest = heket_config.CURRENT_STATE
        tmp = dest + ".tmp"
        
        with open(tmp, "w") as f:
            json.dump({"label": label, "confidence": confidence}, f)
            f.flush()
            os.fsync(f.fileno())

        os.replace(tmp, dest)    

def start_web():
    return subprocess.Popen([
        "gunicorn"
    ])

def do_maintenance():
    print("Time to do maintenance")
    #cutoff = datetime.now() - timedelta(days = 3)
    #search = int(cutoff.timestamp())
    #print("Candidates to delete are", cutoff.isoformat()[:16])

    cur = conn.cursor()
    
    # find the closet record.. bear in mind.. if the pipeline is run sporadically, this might fail..
    #cur.execute(f"""select id, recorded from detections where recorded like ?""", [f"{search}%"])
    #cur.execute(f"""select min(id) from detections where recorded_ts > ? and recorded_ts < ?""", [search - 60, search + 60])

    #rows = cur.fetchall()
    #if len(rows) > 0:
    #    detection_id = rows[0][0]
    buff_seconds = 240 #keeps 300 seconds before and after a review point

        # select records to delete if:
        #   they are old enough
        #   they are unlabeled
        #   they are non frogs OR they are very low confidence frogs
    cur.execute(f"""SELECT d.id, d.file FROM detections d  inner join sources s on d.source_id = s.source_id WHERE 
        s.retention_days > 0 and d.processed_ts < unixepoch('now') - (s.retention_days * 86400)
        AND NOT EXISTS (
            SELECT 1 FROM detection_slices ds LEFT JOIN class_metadata cmd ON COALESCE(ds.labeled, ds.prediction) = cmd.label_name
            WHERE ds.detection_id = d.id AND 
            (ds.labeled is not null or (cmd.target = 1 and ds.confidence >= ?))
        )
    
        AND NOT EXISTS (
            SELECT 1
            FROM detections rd
            INNER JOIN reviews r ON r.detection_id = rd.id
            WHERE rd.source_id = d.source_id
            AND rd.processed_ts BETWEEN
                d.processed_ts - {buff_seconds}
                AND d.processed_ts + {buff_seconds}
        )
    """, [heket_config.CONF_STRONG])


    rows = cur.fetchall()
    print("Deleting", len(rows), "old files")
    for r in rows:
        #delete all the files
        heket_common.delete_file(os.path.join(heket_config.OUT_DIR, r[1]))
        cur.execute("delete from detection_slices where detection_id = ?", [r[0]])
        cur.execute("delete from detections where id = ?", [r[0]])

    cur.execute("DELETE FROM weather WHERE weather_id NOT IN ( SELECT DISTINCT weather_id FROM detections )")
    conn.commit()

    for source in SOURCE_CFGS:
        for label in list(SOURCE_CFGS[source]["bouts"]):
            bout_close(source_id=source,label=label)

    last_backup = heket_common.get_key('backup.last_backup')
    if last_backup is None:
        last_backup = 0
    else:
        last_backup = int(last_backup)

    if last_backup + 24 * 3600 < turtlepond.dates.get_epoch():
        system_backup()

def start_acquisition(source):
    global SOURCE_CFGS

    if SOURCE_CFGS[source].get("subprocess", None) is None:
        SOURCE_CFGS[source]["subprocess"] = subprocess.Popen([
                sys.executable, "heket_acquire.py", str(source),
            ])

def system_backup():
    global BACKUP_THREAD
    global BACKUP_THREAD_LOCK

    with BACKUP_THREAD_LOCK:
        if BACKUP_THREAD is None or not BACKUP_THREAD.is_alive():
            BACKUP_THREAD = threading.Thread(target=system_backup_runner, daemon=True)
            BACKUP_THREAD.start()
        else:
            notify_web(topic="notification", data={"message": "Backup already running"})

def system_backup_runner():
    notify_web(topic="notification", data={"message": "Beginning system backup..."})    
    base_dir = os.path.join(heket_config.DATA_DIR, 'backup')
    date = datetime.now().isoformat()[:19].replace(":","_")
    backup_dir = os.path.join(base_dir, str(datetime.now().year), str(datetime.now().month))
    os.makedirs(backup_dir, exist_ok=True)
    print("Initializing backup to", backup_dir)

    #these paths are backed up to the cloud but NOT encrypted
    #and the destination is treated as immutable... nothing is deleted
    bup_paths = [heket_config.LABELED_DIR, heket_config.CUSTOM_MODEL_DIR]

    #generate a listing of the current files
    files = []

    for p in bup_paths:
        path = Path(p)

        if path.exists():
            for content in path.rglob("*"):
                if content.is_file():
                    files.append(str(content.relative_to(heket_config.DATA_DIR)))

    manifest_file = os.path.join(backup_dir,"manifest")

    with open(manifest_file, "w", encoding="utf-8") as file:
        file.write("\n".join(files))

    env = heket_config.get_rclone_env()

    #backup the paths
    for p in bup_paths:
        com = [ "rclone", "copy", "--immutable", p, os.path.join(env.get("REMOTE"), "backup", Path(p).relative_to(heket_config.DATA_DIR)),
                #"--transfers=1", "--max-transfer=1b", "--cutoff-mode=soft",
                "--stats", "1m", "--stats-one-line", "--log-level", "INFO",
                *shlex.split(heket_config.STORAGE_RCLONE or "") ]
        print(com)
        subprocess.run(com, check=True,env=env)

    db_file = os.path.join(backup_dir,Path(heket_config.DB_FILE).name)
    heket_common.delete_file(db_file)
    heket_common.get_db().execute("VACUUM INTO ?", [db_file])

    conf_file = os.path.join(backup_dir,Path(heket_config.CONFIG_FILE).name)
    heket_common.delete_file(conf_file)
    shutil.copy(heket_config.CONFIG_FILE,conf_file)

    files = [db_file, conf_file, manifest_file]

    with pyzipper.AESZipFile(os.path.join(backup_dir, "backup_" + date + ".zip"), "w", compression=pyzipper.ZIP_DEFLATED) as archive:
        if heket_config.BACKUP_ENCRYPT_KEY:
            archive.setpassword(heket_config.BACKUP_ENCRYPT_KEY.encode("utf-8"))
            archive.setencryption(pyzipper.WZ_AES, nbits=256)

        for f in files:
            p = Path(f)
            archive.write(p, arcname=p.name)
            heket_common.delete_file(f)

        override_dir = Path(os.path.join(heket_config.DATA_DIR, "override")) 

        if override_dir.exists():
            for path in override_dir.rglob("*"):
                if path.is_file():
                    archive.write(path, arcname=str(path.relative_to(heket_config.DATA_DIR)))

    com =   ["rclone", "move", base_dir, os.path.join(env.get("REMOTE"),"backup","snapshots"),
            "--stats", "1m", "--stats-one-line", "--log-level", "INFO",
            *shlex.split(heket_config.STORAGE_RCLONE or "")]

    subprocess.run(com, check=True, env=env)

    notify_web(topic="notification", data={"message": "System backup complete."})
    heket_common.set_key(key="backup.last_backup",value=turtlepond.dates.get_epoch())

def start_archive():
    if heket_config.ARCHIVE:
        env = heket_config.get_rclone_env()
        return subprocess.Popen(
            [
                "rclone", "move", heket_config.ARCHIVE_DIR, env.get("REMOTE"),
                "--stats", "1m", "--stats-one-line", "--log-level", "INFO",
                *shlex.split(heket_config.STORAGE_RCLONE or "")
            ],
            env=env,
        )      
    else:
        print("Archive disabled.")
        return None

def start_data_layer():
    #datasette -h 0.0.0.0 -i /opt/frognet-app/data/results.db
    if heket_config.DATA_ACCESS:
        return subprocess.Popen(
            [
                "datasette", "-h", "0.0.0.0",
                "-i", heket_config.DB_FILE
            ],
        )      
    else:
        print("Data layer disabled.")
        return None

# ==== MAIN LOOP ====
def main():
    global reload_flag
    global weather
    global SOURCE_CFGS
    global model
    sleep_time = int(model.slice_time)
    maintenance_offset = 3600
    maintenance_time = 0
    last_file = time.time()
    quiet_seconds = 20
    bout_clean_orphan()
    loop = True
    while loop:
        print("Starting acquisition...")
        for source in SOURCE_CFGS:
            start_acquisition(source)

        print("Starting web...")
        web = start_web()

        print("Starting archive...")
        archive = start_archive()

        print("Starting data access layer...")
        data_access = start_data_layer()

        try:
            while True:
                if weather is not None and time.time() > weather["update_after"]:
                    update_weather()
                #files = sorted(os.listdir(heket_config.IN_DIR))
                files = [f for f in os.listdir(heket_config.IN_DIR) if os.path.isfile(os.path.join(heket_config.IN_DIR, f))]

                for f in files:
                    path = os.path.join(heket_config.IN_DIR, f)
                    
                    # skip newest file (still being written)
                    if f == files[-1]:
                        continue

                    process_file(path)
                    last_file = time.time()

                for source in SOURCE_CFGS:
                    if SOURCE_CFGS[source].get("subprocess", None) is None:
                        #print("No source is configured for id", source)
                        #heket_config.save_alert("⚠️ No audio source configured for " + str(source))
                        start_acquisition(source)
                    elif SOURCE_CFGS[source]["subprocess"].poll() is not None:
                        print("acq died, restarting...")
                        SOURCE_CFGS[source]["subprocess"] = None
                        heket_config.save_alert("⚠️ Audio recording process stopped for source " + str(source))
                        start_acquisition(source)

                # check if web died
                if web.poll() is not None:
                    print("web died, restarting...")
                    heket_config.save_alert("⚠️ Web app failed")
                    web = start_web()

                if not heket_config.DATA_ACCESS and data_access is not None:
                    #data access was turned off
                    print("Killing the data access layer")
                    heket_common.kill_proc(data_access)
                elif (data_access is None and heket_config.DATA_ACCESS) or (data_access is not None and data_access.poll() is not None):
                    print("Restarting the data access layer")
                    data_access = start_data_layer()

                if reload_flag:
                    reload_config()

                if not heket_config.ARCHIVE and archive is not None:
                    #if the user disables archiving and it's running, kill it
                    heket_common.kill_proc(archive)

                if time.time() > maintenance_time:
                    do_maintenance()
                    maintenance_time = time.time() + maintenance_offset

                    if archive is None or archive.poll() is not None:
                        # if there is no process or it exited, kick it off
                        archive = start_archive()

                time.sleep(sleep_time)
        except Exception as e:
            print(f"An unexpected error occurred: {e}")
        finally:
            print("Stopping...")

            for source in SOURCE_CFGS:
                for label in list(SOURCE_CFGS[source]["bouts"]):
                    bout_close(source_id=source,label=label,force=True)

                if SOURCE_CFGS[source].get("subprocess", None) is not None:
                    heket_common.kill_proc( SOURCE_CFGS[source]["subprocess"] )

            heket_common.kill_proc(web)
            heket_common.kill_proc(archive)
            heket_common.kill_proc(data_access)

            loop = False

TARGET_LABELS = cache_targets()

app = None
app = Flask(__name__)
app.secret_key = "super secret key"

def api_control():
    global app
    app.run(host="127.0.0.1", port=4999, threaded=True)

@app.route("/reload_config", methods=["POST"])
def api_reload_config():
    return json.dumps(do_api_call("reload_config"))

@app.route("/reload_targets", methods=["POST"])
def api_reload_targets():
    return json.dumps(do_api_call("reload_targets"))

@app.route("/backup", methods=["POST"])
def api_backup():
    return json.dumps(do_api_call("backup"))

@app.route("/acquire_status", methods=["GET"])
def acquire_status_get():
    global SOURCE_CFGS
    res = []

    for r in SOURCE_CFGS:
        res.append( {"source_id": r, "status": SOURCE_CFGS[r]["status"]} )

    return res

@app.route("/acquire_status", methods=["POST"])
def acquire_status_post():
    global SOURCE_CFGS
    data = request.get_json()
    SOURCE_CFGS[ data["source_id"] ]["status"] = data["status"]
    notify_web(topic="source_state", data={"source_id": data["source_id"], "status": data["status"]})
    return {}

def do_api_call(command, opts={}):
    ok = True
    msg = None
    global TARGET_LABELS

    try:
        if command == "reload_config":
            handle_reload(None,None)
            msg = "Configuration reloaded"
        elif command == "reload_targets":
            print("Reloading targets")
            TARGET_LABELS = cache_targets()            
        elif command == "backup":
            print("Starting manual backup")
            system_backup()
    except Exception as e:
        ok = False
        msg = "Command failed"
    
    return {"success": ok, "message": msg}
    
threading.Thread(target=api_control, daemon=True).start()

if __name__ == "__main__":
    main()