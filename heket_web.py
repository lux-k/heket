# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import threading
from flask import Flask, send_file, send_from_directory, request, redirect, url_for, flash, get_flashed_messages, session, Response, abort, make_response
import time
import sqlite3
import heket_config
import heket_common

heket_common.migrate_versions()

import os
import shutil
from pathlib import Path
import subprocess
import signal
from datetime import datetime, timedelta, timezone
import tempfile
import re
import json
from dotenv import load_dotenv, set_key
import heket_classifier
import math
from urllib.parse import urlencode
import requests
import queue
import turtlepond.dates
import turtlepond.storage
import tarfile
import re
import heket_audio_source
import turtlepond.html
import sys
import jmespath
import io
import csv
import uuid
import xml.etree.ElementTree as ET
import zipfile

LABEL_CANDS = []
CUSTOM_MODELS = []
ALERTS = []
ALERTS_CHECKED = 0
TRAINING = None
NAME_CACHE = {}
SOURCE_NAMES = {}
STATUS_SOURCES = {}

PAM_DEV = None
SSE_MSG = None
SSE_COND = threading.Condition()
LAST_HEARD = None

SSE_CLIENT_COUNT = 0
SSE_CLIENT_LOCK = threading.Lock()

SUBSCRIBERS = set()
SUBSCRIBERS_LOCK = threading.Lock()

MESSAGING="SSE"

CAPS = None
EXTERNS = True
PACK_CACHE = []
PACK_DL = False
DWC_DEFAULTS = {}

SHARES_IN_PROGRESS = {}



if EXTERNS:
    def update_caps():
        global CAPS

        try:
            res, conf = heket_common.test_key()
        except Exception as e:
            res = False

        if res:
            CAPS = conf["capabilities"]
    threading.Thread(target=update_caps, daemon=True).start()

def sharing_ok():
    global EXTERNS
    global CAPS

    if EXTERNS is False:
        return False

    if False:
        if CAPS is None:
            return False

        if len(CAPS) == 0:
            return False

    return True

def load_status_sources():
    global STATUS_SOURCES

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""select source_id, name from sources where enabled = ? and type in ('ext')""", [1])
    #cur.execute("""select source_id, name from sources where enabled = ? and type in ('ext')""", [0])
    
    idx = {}
    try:
        response = requests.get("http://localhost:4999/acquire_status")
        res = response.json()
        for r in res:
            idx[ r["source_id"] ] = r["status"]
    except:
        pass

    STATUS_SOURCES = {}

    rows = cur.fetchall()
    for r in rows:
        status = "unknown"
        if r[0] in idx:
            status = idx[r[0]]
        STATUS_SOURCES[r[0]] = {"name": r[1], "status": status}

def get_db():
    return heket_common.get_db()

def update_labels():
    global LABEL_CANDS

    LABEL_CANDS = heket_common.labels_get()

def update_source_names():
    global SOURCE_NAMES

    conn = get_db()
    cur = conn.cursor()

    cur.execute("select source_id, name from sources")
    rows = cur.fetchall()
    for r in rows:
        SOURCE_NAMES[r[0]] = r[1]

def update_models():
    global CUSTOM_MODELS
    
    cm_dir = Path(heket_config.CUSTOM_MODEL_DIR)
    if cm_dir.is_dir():
        CUSTOM_MODELS = sorted([p.name for p in cm_dir.iterdir() if str(p).endswith(".pkl") or str(p).endswith(".keras")], reverse=True)
    else:
        CUSTOM_MODELS = []

# obsolete
def check_training():
    global ALERTS_CHECKED
    global TRAINING
    
    if TRAINING is not None and TRAINING.poll() is not None:
        #training finish
        heket_config.save_alert("Model training finished")
        ALERTS_CHECKED = 0
        TRAINING = None
        update_models()    

def update_dwc_defaults(new_vals=None):
    global DWC_DEFAULTS
    key = "dwc.defaults"
    if new_vals is None:
        db_vals = heket_common.get_key(key)
        if db_vals is not None:
            DWC_DEFAULTS = json.loads(db_vals)
    else:
        heket_common.set_key(key=key,value=json.dumps(new_vals))
        DWC_DEFAULTS=new_vals

def make_dwc_export_form():
    global DWC_DEFAULTS

    form =   {
            "dwc_creator": {
                "type": "text",
                "label": "Creator/Organization",
                "required": True,
            },
            "dwc_contact": {
                "type": "text",
                "label": "Contact email",
                "required": True,
            },
            "dwc_orcid": {
                "type": "text",
                "label": "ORCID",
                "required": True,
            },
            "dwc_scientific_name": {
                "type": "text",
                "label": "Scientific name",
                "required": True,
            },
            "dwc_common_name": {
                "type": "text",
                "label": "Common name",
                "required": True,
            },
            "dwc_verification": {
                "type": "select",
                "label": "Verification",
                "required": True,
                "options": ['Unverified', 'Human verified','Expert Verified']
            },
            "dwc_location_disclosure": {
                "type": "select",
                "label": "Location disclosure",
                "required": True,
                "options": ['Generalized', 'Precise', 'Excluded']
            },
            "dwc_license": {
                "type": "select",
                "label": "License",
                "required": True,
                "options": ['All rights reserved', 'CC0 1.0', 'CC BY 4.0', 'CC BY-NC 4.0']
            },
            "dwc_remarks": {
                "type": "textarea",
                "label": "Remarks",
                "required": True,
            },
        }
    html = turtlepond.html.render_fields(form,values=DWC_DEFAULTS)
    return html

def update_alerts():
    global ALERTS
    global ALERTS_CHECKED
    
    check_training()
    
    if ALERTS_CHECKED < time.time() + 60:
        ALERTS = heket_config.get_alerts()
        if ALERTS:
            Path(heket_config.ALERT_FILE).unlink(missing_ok=True)
        ALERTS_CHECKED = time.time()
        
update_labels()
update_models()
update_source_names()
load_status_sources()
update_dwc_defaults()
print("Labels: ", LABEL_CANDS)
print("Models: ", CUSTOM_MODELS)

heket_common.db_setup()

app = Flask(__name__)
app.secret_key = "super secret key"

def make_page(title = "Home", content = ""):
    global ALERTS
    global MESSAGING
    global STATUS_SOURCES
    update_alerts()
    html = f"<html><head><title>Heket v{heket_config.VERSION:.2f}: {title}</title>"
    html += """
<!--
Copyright (c) 2026 Kevin Lux
SPDX-License-Identifier: AGPL-3.0-only
-->
<link rel="stylesheet" href="/web_assets/style.css">
<link rel="apple-touch-icon" sizes="180x180" href="/web_assets/icons/apple-touch-icon.png">
<link rel="icon" type="image/png" sizes="32x32" href="/web_assets/icons/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/web_assets/icons/favicon-16x16.png">
<link rel="manifest" href="/web_assets/icons/site.webmanifest">
<script src="/web_assets/heket.js" defer></script>
</head><body>
<div id="spectrogram-preview">
    <div id="spectrogram-area">
        <img id="spectrogram-image" onerror="this.onerror=null; this.alt='The graph is not available.'" width="500">
        <div id="spectrogram-playhead"></div>
        <div id="spectrogram-labels"></div>
    </div>
    <div id="spectrogram-label-update"><br>
    Model prediction was <div style="display: inline" id="slice-model-prediction"></div> """
    html += make_curation_select(id="slice-curation")
    html += """<br><br>
    <button id="slice-replay-button">▶</button><br><br>
    Apply label of  """

    html += make_label_select(id="slice-label")
    html += """
    
    <button id="slice-save-label-button">Save</button><br><br>
    </div>
</div>
<div id="weather">
</div>
<dialog id="share_detection_dialog">
    <h2>Share Detection</h2>
    <ul><span id="share_detection_text"></span></ul>

    <form>
    <h2>With</h2>
    <ul><span id="share_detection_recips"></span>

    <input type="hidden" id="share_detection_id" name="detection_id">
    
    </ul>
    <center>
    <br><button type="button" onclick="shareDetection()">Share</button>  <button type="button" onclick="showDarwinExport()">Export</button>  <button type="button" onclick="this.closest('dialog').close()">Close</button><br><br>
    </form>

    </center>
    </form>
</dialog>
<dialog id="darwin_export_dialog">
    <h2>Export Detection</h2>
    <form>
    <ul>

"""

    html += make_dwc_export_form()
    html += """
    </ul>
    <center>
    <br><button type="button" onclick="exportDarwin()">Export</button> <button type="button" onclick="this.closest('dialog').close()">Close</button><br><br>
    </form>

    </center>
    </form>
</dialog>
<dialog id="source_info_dialog">
    <h2>Source</h2>
    <ul>
    Name: <span id="source_info_name"></span><br>
    Type: <span id="source_info_type"></span>
    </ul>

    <h2>Add Record</h2>
    <ul>
    Record Type: <select id="source_info_new_record_select" onchange="source_info_change_record(this.value)"></select>
    </ul>

    <h2>Current Records</h2>
    <ul><div id="source_info_records_form"></div></ul>

    <center><button type="button" onclick="this.closest('dialog').close()">Close</button></center>
</dialog>
<dialog id="record_dialog">
    <h2><span id="record_form_action"></span> Record</h2>

    <input type="hidden" id="record_form_source_id">
    <input type="hidden" id="record_form_record_def_id">
    <input type="hidden" id="record_form_record_id">
    Observed <input type="datetime-local" id="record_observed_datetime" /><br><br>
    <div id="record_form"></div>
    <br>
    <center>
    <button type="button" id="source_info_new_record">Save</button>  <button type="button" onclick="this.closest('dialog').close()">Cancel</button>
    </center>
    </ul>
</dialog>
<dialog id="species_info_dialog" style="max-width: 700px">
    <h2><span id="species_info_title"></span></h2>
    <span id="species_info_writeup"></span><br><br>
    <center><button  style="margin: 12px" type="button" onclick="this.closest('dialog').close()">Close</button></center>
</dialog>
"""    
    messages = get_flashed_messages()
    messages[:0] = ALERTS
  

    html += f"<div id=\"toast\""
    if messages:
        html += ">"
        for m in messages:
            html += f"{m}<br>"
    else:
        html += " style=\"display: none\">"
    html += "</div>"
        
    html += "<div class=\"frog_floater\"><button id=\"frog-calling-button\" style=\"height: 60px; background: var(--heket-light-gold)\">&#128056;<br>Frog Calling</button></div>"

    if len(STATUS_SOURCES) > 0:
        html += "<div class=\"status_floater\">"
        for r in STATUS_SOURCES:
            html += f"<div id=\"source-status-{r}\" class=\"status-item {STATUS_SOURCES[r]['status']}\"><span class=\"status-dot\"></span><span>{STATUS_SOURCES[r]['name']}</span></div>"
        html += "</div>"

    url = url_for("index")
    html +="<div style=\"width: 100%; margin-bottom: 20px; text-align: center;\">"
    html += f"<a href=\"{ url }\"><img src=\"/web_assets/heket_logo_small.png\"></a><div id=\"last-heard\"></div></div><br>"
    html += content
    html += "<br><center><div style=\"width: 100%; margin-bottom: 20px;\">"
    html += f"Heket v{heket_config.VERSION:.2f} by <a href=\"mailto:kevin@turtlepond.us\">Kevin Lux</a>; Settings <a href=\"setup\">&#x2699;</a>; <a href=\"https://www.gnu.org/licenses/agpl-3.0.txt\">AGPLv3</a>; Github <a href=\"{heket_config.GITHUB_REPO}\"><img height=\"15\" width=\"15\" src=\"/web_assets/github.svg\"></a>; <a href=\"https://turtlepond.us\">TurtlePond.us</a><br>"
    html += "</div></center>"
    html += """
<script>
"""
    if MESSAGING=="SSE":
        html += """
"""

    if MESSAGING=="POLLING":
        html += """
async function pollSoundscape() {
    try {
        const response = await fetch('/last_heard');
        const data = await response.json();
        updateSoundscapeHTML(data);
    } catch (error) {
        console.error('Failed to update soundscape:', error);
    }
}

setInterval(pollSoundscape, 5000);
pollSoundscape();
"""
    html += "</script>"
    html += "</body></html>"
    return html

def paginate(url, var, page, max_pages):
    html = ""
    new_dict = dict(request.args)
    
    if var not in new_dict:
        new_dict[var] = 1
        
    html = "Page "
    if page > 1:
        new_dict[var] = page - 1
        html += "<a href=\"" + url_for(url, **new_dict) + "\">◀</a> " #&#11207;
        
    html += f"<form style=\"display: inline\" method=\"GET\" action=\"{url_for(url)}\"><input style=\"width: 50px\" name=\"{var}\" value=\"{page}\">"
    for m in new_dict:
        if m == var:
            continue
        else:
            html += f"<input name=\"{m}\" value=\"{new_dict[m]}\" type=\"hidden\">"
            
    html += "</form> "

    if page < max_pages:
        new_dict[var] = page + 1
        html += "<a href=\"" + url_for(url, **new_dict) + "\">▶</a>" #&#11208;

    session[var] = page

    return html
    
def args_session_default(var, default):
    if var in request.args:
        return request.args.get(var)
    elif var in session:
        return session.get(var)
    else:
        return default

def make_curation_select( id ):
    html = ""
    html += f"<select id=\"{id}\" onchange=\"save_slice_curation()\">"
    html += "<option value=\"\">&#10067;</option>"
    html += "<option value=\"1\""
#    if current == 1:
#        html += " selected"
    html += ">&#128077;</option>"
    
    html += "<option value=\"0\""
 #   if current == 0:
 #       html += " selected"
    html += ">&#128078;</option>"
    html += "</select>"
    return html
    
def make_label_select(id=""):
    global LABEL_CANDS
    html = f"<select name=\"label\""
    if len(id) > 0:
        html += f" id=\"{id}\""
    html += ">"
    html += f"<option></option>"
    for label in LABEL_CANDS:
        html += f"<option>{label}</option>"
    html += "</select> "
    return html

def source_id_to_name(source_id):
    global SOURCE_NAMES

    if source_id in SOURCE_NAMES:
        return SOURCE_NAMES[source_id]
    else:
        return str(source_id)
    
def make_label_form(rec=None, file=None, route=None, source_id=0):
    found = os.path.isfile(os.path.join(heket_config.OUT_DIR, file))
    html = ""
    if found:
#        html += f"<form method=\"POST\" action=\"/label_apply\">"
        html += f"<div class=\"detection-item\" data-event-id=\"{rec}\">&#128202;</div>"
        html += f"<audio controls style=\"height:10px;\" src=\"recordings/{file}\"></audio>"
        if sharing_ok():
            html += f"<span style=\"cursor: pointer;\" onclick=\"showShareDialog({rec})\">&#127758;</span> "
#        html += f"<input type=\"hidden\" name=\"rec\" value=\"{rec}\">"
        
#        if route is not None:
#            html += f"<input type=\"hidden\" name=\"route\" value=\"{route}\">"
        
#        html += make_label_select()
 #       html += "<button type=\"submit\">Label</button>"
 #       html += "</form>"
        html += "🎤" + f"<span style=\"cursor: pointer;\" onclick=\"showSourceDialog({source_id})\">{source_id_to_name(source_id)}</span> "
    else:
        html += "<br>Recording not found."
    return html

def weather_c_to_f( c ):
    return round((c * 1.8) + 32, 2)    

def weather_mb_to_inhg( mb ):
    return round(mb * 0.02953, 2)

def make_weather(weather):
    html = ""
    #the DB stores metric data
    #html += "&#127777; "
    html += "&nbsp;T "
    if heket_config.WEATHER_UNITS == "imperial":
        #imperial
        html += f"{round(weather_c_to_f(weather['temp_c']),0)}&#176; F"
    else:
        #metric
        html += f"{round(weather['temp_c'],0)}&#176; C"
    
    html += "<br>"
    #html += f"&#128167; {round(weather['humidity'],0)} %<br>"
    html += f"&nbsp;H {round(weather['humidity'],0)} %<br>"
    
    #html += "&nbsp;P "
    html += "&nbsp;P "
    if heket_config.WEATHER_UNITS == "imperial":
        #imperial
        html += f"{weather_mb_to_inhg(weather['pressure_mb'])} inHg"
    else:
        #metric
        html += f"{weather['pressure_mb']} millibars"
    
    html += "<br>"
    if weather["rain_rate_mm"] > 0:
        html += "&#9748; Raining"
    else:
        html += "&nbsp;Not raining"

    if "date_ts" in weather:
        moon = moon_phase(turtlepond.dates.epoch_to_datetime(weather["date_ts"]))
        html +=  f"<br>{moon['icon']} {moon['description']} ({moon['illumination']:.0%} illuminated)" 

    return html

def moon_phase(dt: datetime = None) -> dict:
    """
    Returns approximate geocentric lunar phase, illumination,
    phase description, and Unicode icon.
    """
    if dt is None:
        dt = datetime.now(timezone.utc)

    epoch = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    d = (dt - epoch).total_seconds() / 86400.0

    def sin(x):
        return math.sin(math.radians(x))

    def cos(x):
        return math.cos(math.radians(x))

    # Mean orbital arguments (degrees)
    Ls = (280.46646 + 0.98564736 * d) % 360
    Ms = (357.52911 + 0.98560028 * d) % 360
    Lm = (218.31645 + 13.17639648 * d) % 360
    Mm = (134.96340 + 13.06499295 * d) % 360
    D = (297.85019 + 12.19074912 * d) % 360
    F = (93.27210 + 13.22935024 * d) % 360

    # Corrected solar longitude
    sun_lon = (
        Ls
        + 1.914602 * sin(Ms)
        + 0.019993 * sin(2 * Ms)
        + 0.000289 * sin(3 * Ms)
    )

    # Corrected lunar longitude
    moon_lon = (
        Lm
        + 6.289 * sin(Mm)
        + 1.274 * sin(2 * D - Mm)
        + 0.658 * sin(2 * D)
        + 0.214 * sin(2 * Mm)
        - 0.186 * sin(Ms)
        - 0.114 * sin(2 * F)
        + 0.059 * sin(2 * D - 2 * Mm)
        + 0.057 * sin(2 * D - Ms - Mm)
        + 0.053 * sin(2 * D + Mm)
        + 0.046 * sin(2 * D - Ms)
        + 0.041 * sin(Ms - Mm)
        - 0.035 * sin(D)
        - 0.031 * sin(Ms + Mm)
    )

    # Approximate lunar latitude
    moon_lat = (
        5.128 * sin(F)
        + 0.280 * sin(Mm + F)
        + 0.277 * sin(Mm - F)
        + 0.173 * sin(2 * D - F)
    )

    # Relative ecliptic longitude
    angle = (moon_lon - sun_lon) % 360

    phase = angle / 360.0
    illumination = (1 - cos(angle) * cos(moon_lat)) / 2

    phases = [
        ("New Moon", "🌑"),
        ("Waxing Crescent", "🌒"),
        ("First Quarter", "🌓"),
        ("Waxing Gibbous", "🌔"),
        ("Full Moon", "🌕"),
        ("Waning Gibbous", "🌖"),
        ("Last Quarter", "🌗"),
        ("Waning Crescent", "🌘")
    ]

    description, icon = phases[int(phase * 8 + 0.5) % 8]

    return {
        "phase": phase,
        "illumination": illumination,
        "description": description,
        "icon": icon
    }

def label_to_name( label ):
    global NAME_CACHE
    
    ret_val = None
    if label in NAME_CACHE:
        ret_val = NAME_CACHE[label]
    else:
        conn = get_db()
        cur = conn.cursor()
    
        cur.execute("SELECT common_name from class_metadata where label_name = ?", [label])
        rows = cur.fetchall()
        if len(rows) > 0:
            if len(rows[0][0]) > 0:
                ret_val = NAME_CACHE[label] = rows[0][0]
            else:
                ret_val = NAME_CACHE[label] = label

    if ret_val is None:
        return label
    else:
        return ret_val
        
def make_detection_infoline( id, recorded, file, curated, weather, route=None, slices=None, slice_filter=None, interesting=None):
    html = ""
    extra=""
    if route is not None:
        extra="&" + urlencode( {"route": route} )
    html += f"<abbr title=\"Delete detection\"><a href=\"detection_delete?id={id}{extra}\" style=\"color: red\" onclick=\"return confirm('Delete this detection?')\">&#8998;</a></abbr> " #&#9940;
    html += f"<a href=\"/review_process?detection_id={id}\">{recorded}</a> "
    if weather is not None:
        html += f"<div class=\"weather-item\" data-event-id=\"{make_weather( weather )}\">&#9925;</div>"
    html += " — "

    findings = []
    training = False
    for s in slices:
        if slice_filter is not None and not slice_filter(s):
            pass
        else:
            class_name = s["prediction"]
            f = f"<a onclick=\"showSpeciesInfoDialog('{s['prediction']}')\">{ label_to_name(s['prediction']) }</a> ({s['confidence']:.2f}) "
            match s["curation"]:
                case None:
                    f += "&#10067;"
                case 0:
                    f += "&#128078;"
                case 1:
                    f += "&#128077;"

            if s["labeled"] is not None:
                training = True
                if s["labeled"] != s["prediction"]:
                    f += f"&#x2192; { label_to_name(s['labeled']) } "
                    class_name = s["labeled"]
            findings.append(f)

    html += ", ".join(findings)
#obsolete
#    html += f"<form style=\"display: inline\" method=\"POST\" action=\"/curate\">"
#    html += f"<input type=\"hidden\" name=\"rec\" value=\"{id}\">"    
#    html += make_curation_select(curated) + " "
#    if route is not None:
#        html += f"<input type=\"hidden\" name=\"route\" value=\"{route}\">"
#    html += "</form> "

    if training:
        html += "<abbr title=\"Included in training\">&#9989;</abbr> "

    if interesting is not None:
        html += f"<abbr title=\"Interesting score\">🔍</abbr> {interesting['score']:.2f} "

    return html

def make_detection( id, recorded, file, curated, source_id=0, weather=None, route=None, slices=None, slice_filter=None, interesting=None):
    html = ""
    if weather is not None and weather["temp_c"] is None:
        weather = None
    html += make_detection_infoline(id=id, recorded=recorded, file=file, slices=slices, curated=curated, weather=weather, route=route, slice_filter=slice_filter,interesting=interesting)
    html += "<div style=\"display:flex; align-items:center; gap:10px; line-height:1;\">"
    html += make_label_form( rec=id, file=file, route=route, source_id=source_id )
    html += "</div>"
    return html

@app.route("/")
def index():
    global SOURCE_NAMES
    if len(SOURCE_NAMES) == 0:
        return redirect(url_for("setup_page"))
    check_training()
    
    conn = get_db()
    cur = conn.cursor()
    
    html = ""
    limit = 5
    
    frog_page = int(args_session_default("fp", 1))
    iffy_page = int(args_session_default("ip", 1))
    bout_page = int(args_session_default("bp", 1))
    inte_page = int(args_session_default("ipp", 1))

    cur.execute(f"""
        SELECT COUNT(*)
        FROM detections d
        WHERE EXISTS (
            SELECT 1
            FROM detection_slices ds
            JOIN class_metadata cmd
                ON cmd.label_name = COALESCE(ds.labeled, ds.prediction)
            WHERE ds.detection_id = d.id
            AND (ds.labeled is not null or ds.confidence > ?)
            AND cmd.target = 1
        )
    """,[heket_config.CONF_STRONG])
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    cur.execute("""SELECT
    d.id,
    d.recorded_ts,
    d.file,
    d.curated,
    w.temp_c,
    w.humidity,
    w.pressure_mb,
    w.rain_rate_mm,
    s.source_id
FROM detections d
LEFT JOIN weather w
    ON d.weather_id = w.weather_id
join sources s
    on d.source_id = s.source_id
WHERE EXISTS (
    SELECT 1
    FROM detection_slices ds
    JOIN class_metadata cmd
        ON cmd.label_name = COALESCE(ds.labeled, ds.prediction)
    WHERE ds.detection_id = d.id
      AND (ds.labeled is not null or ds.confidence > ?)
      AND cmd.target = ?
)
ORDER BY d.recorded_ts DESC
LIMIT ? OFFSET ?""", [heket_config.CONF_STRONG, 1, limit, (frog_page - 1) * limit])

    rows = cur.fetchall()
    html += "<div class=\"maingrid\">"

    html += "<div class=\"maincard\">"
    html += "<h1>Strong Detections</h1>"
    html += "<ul>"

    for r in rows:
        html += f"<li>"
        weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
        html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2], slices=detection_get_slices(r[0]),
                                curated = r[3], weather = weather, slice_filter=lambda d: d["target"] == 1, source_id=r[8])
        html += "</li>"
        html += "<br>"
    html += "<li style=\"list-style-type: none;\">" + paginate("index", "fp", frog_page, max_page) + "</li>"
    html += "</ul>"
    
    html += "</div>"

    html += "<div class=\"maincard\">"
    html += "<h1>Detection Bouts</h1><ul>"
    html += "<h2>Review</h2><ul>"
    cur.execute(f"""
    SELECT count(*)  
    FROM bouts
    """)
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    cur.execute(f"""
    SELECT bout_id, label, start_ts, end_ts, clips, conf_min, conf_max from bouts order by start_ts desc
    LIMIT ? offset ?
    """, [limit, (bout_page - 1) * limit])

    rows = cur.fetchall()
    if len(rows) == 0:
        html += f"<li><i>none</i><br><br></li>"
    else:
        for r in rows:
            html += f"<li>"
            if r[3] is not None:
                html += f"<abbr title=\"Delete bout\"><a href=\"bout_delete?id={r[0]}\" style=\"color: red\" onclick=\"return confirm('Delete this bout?')\">&#8998;</a></abbr> "
            html += f"<a href=\"bout_review?bout_id={r[0]}\">{label_to_name(r[1])}</a> "
            if r[3] is None:
                html += f"since {turtlepond.dates.epoch_to_local(r[2])}"
            else:
                html += f"from {turtlepond.dates.epoch_to_local(r[2])} until {turtlepond.dates.epoch_to_local(r[3])}"
                if r[5] is not None and r[6] is not None:
                    html += f"<br>{r[4]} detections ranging from {r[5]:.2f} to {r[6]:.2f}"
            html += "</li>"
            html += "<br>"

    html += "<li style=\"list-style-type: none;\">" + paginate("index", "bp", bout_page, max_page) + "</li>"
    html += "</ul>"
    
    html += "<h2>Create</h2><ul>"
    html += "<form method=\"POST\" action=\"bout_create\">Beginning <input name=\"bout_start\" placeholder=\"2025-01-01T01:23\"> until <input name=\"bout_end\" placeholder=\"2025-01-01T01:23\"><br>for label "
    html += make_label_select() + "<button type=\"submit\">Create</button></form>"
    html += "</ul>"

    html += "</ul>"
    html += "</div>"

    html += "<div class=\"maincard\">"
    html += "<h1>Target Detections</h1><ul>"
    
    cur.execute("""SELECT
    COALESCE(ds.labeled, ds.prediction) AS label,
    COUNT(DISTINCT ds.detection_id) AS detection_count
    FROM detection_slices ds LEFT JOIN class_metadata cmd
    ON cmd.label_name = COALESCE(ds.labeled, ds.prediction)
    where cmd.target = 1
    GROUP BY COALESCE(ds.labeled, ds.prediction)
    order by detection_count desc""")

    rows = cur.fetchall()

    if len(rows) == 0:
        html += f"<i>none</i>"
    else:
        for r in rows:
            html += f"<a href=\"class_review?class={r[0]}\">{label_to_name(r[0])}</a> — {r[1]:,}<br>"    

    html += "</ul>"
    html += "<h1>Non-Target Detections</h1><ul>"
    
    cur.execute("""SELECT
    COALESCE(ds.labeled, ds.prediction) AS label,
    COUNT(DISTINCT ds.detection_id) AS detection_count
    FROM detection_slices ds LEFT JOIN class_metadata cmd
    ON cmd.label_name = COALESCE(ds.labeled, ds.prediction)
    where cmd.target = 0 or cmd.target is null
    GROUP BY COALESCE(ds.labeled, ds.prediction)
    order by detection_count desc""")

    rows = cur.fetchall()

    if len(rows) == 0:
        html += f"<i>none</i>"
    else:
        html += "<div style=\"width: fit-content; overflow-y: auto; height: 200px; padding-right: 10px;\">"

        for r in rows:
            html += f"<li><a href=\"class_review?class={r[0]}\">{label_to_name(r[0])}</a> — {r[1]:,}</li>"    

        html += "</div>"
    html += "</div>"
    
    html += "<div class=\"maincard\">"
    html += "<h1>Iffy Detections</h1><ul>"

    cur.execute(f"""
        SELECT COUNT(*)
        FROM detections d
        WHERE EXISTS (
            SELECT 1
            FROM detection_slices ds
            WHERE ds.detection_id = d.id
            AND ds.confidence > ? and ds.confidence < ? and ds.labeled is null
        ) and file not like  \"recording%\"
    """,[heket_config.CONF_IFFY_MIN, heket_config.CONF_IFFY_MAX])
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    cur.execute("""SELECT
        d.id, d.recorded_ts, d.file, d.curated, w.temp_c, w.humidity, w.pressure_mb,  w.rain_rate_mm, s.source_id
        FROM detections d LEFT JOIN weather w
        ON d.weather_id = w.weather_id
        join sources s
            on d.source_id = s.source_id
        WHERE EXISTS (
            SELECT 1
            FROM detection_slices ds
            WHERE ds.detection_id = d.id
            AND ds.confidence >= ? and ds.confidence <= ? and ds.labeled is null
        )
        ORDER BY d.recorded_ts DESC
        LIMIT ? OFFSET ?""", [heket_config.CONF_IFFY_MIN, heket_config.CONF_IFFY_MAX, limit, (iffy_page - 1) * limit])

    rows = cur.fetchall()
    for r in rows:
        weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
        html += f"<li>"
        html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2], curated = r[3], weather=weather, source_id=r[8], 
                                slices=detection_get_slices(r[0]), slice_filter=lambda d: d["confidence"] >= heket_config.CONF_IFFY_MIN and d["confidence"] <= heket_config.CONF_IFFY_MAX)
        html += "</li>"
        html += "<br>"

    html += "<li style=\"list-style-type: none;\">" + paginate("index", "ip", iffy_page, max_page) + "</li>"
    html += "</ul>"
    html += "</div>"


    html += "<div class=\"maincard\">"
    html += "<h1>Interesting Detections</h1><ul>"

    cur.execute(f"""
        SELECT COUNT(*)
        FROM detections d inner join detection_metrics dm on d.id = dm.detection_id inner join metrics m on dm.metric_id = m.metric_id
        WHERE m.metric = ? and EXISTS (
            SELECT 1
            FROM detection_slices ds
            WHERE ds.detection_id = d.id 
            AND ds.confidence <= ? and ds.labeled is null
        ) 
    """,["interesting", heket_config.CONF_IFFY_MAX])
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    cur.execute("""SELECT
        d.id, d.recorded_ts, d.file, d.curated, w.temp_c, w.humidity, w.pressure_mb,  w.rain_rate_mm, s.source_id, dm.score, m.method, m.version
        FROM detections d inner join detection_metrics dm on d.id = dm.detection_id LEFT JOIN weather w
        ON d.weather_id = w.weather_id
        join sources s
            on d.source_id = s.source_id
        inner join metrics m on dm.metric_id = m.metric_id
        WHERE m.metric = ?            
        and EXISTS (
            SELECT 1
            FROM detection_slices ds
            WHERE ds.detection_id = d.id 
            AND ds.confidence <= ? and ds.labeled is null
        )
        ORDER BY dm.score DESC
        LIMIT ? OFFSET ?""", ["interesting", heket_config.CONF_IFFY_MAX, limit, (inte_page - 1) * limit])

    rows = cur.fetchall()
    if len(rows) == 0:
        html += "None found<br><br>"

    for r in rows:
        weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
        html += f"<li>"
        html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2], curated = r[3], weather=weather, source_id=r[8], interesting={"score": r[9], "method": r[10], "version": r[11]},
                                slices=detection_get_slices(r[0]), slice_filter=lambda d: d["confidence"] >= heket_config.CONF_IFFY_MIN and d["confidence"] <= heket_config.CONF_IFFY_MAX)
        html += "</li>"
        html += "<br>"

    html += "<li style=\"list-style-type: none;\">" + paginate("index", "ipp", inte_page, max_page) + "</li>"
    html += "</ul>"
    html += "</div>"

    html += "<div class=\"maincard\">"

    cur.execute(f"""SELECT id, recorded from reviews order by id desc""")

    rows = cur.fetchall()

    html += "<td valign=\"top\"><h1>Events</h1><ul><h2>Review</h2><ul>"
    if len(rows) == 0:
        html += f"<li><i>none</i></li>"
    else:
        for r in rows:
            html += f"<li><a href=\"review_process?id={r[0]}\">{r[1]}</a></li>"    
    
    html += "</ul></ul><ul><h2>Create</h2>"
    html += "<form method=\"POST\" action=\"review_manual\">Time: <input name=\"time\" placeholder=\"2025-01-01T01:23\"> <button type=\"submit\">Create</button></form>"
    
    html += "</ul></ul>"
    html += "</div>"

    html += "<div class=\"maincard\">"
    html += "<h1>Model</h1>"
    curr_model = Path(heket_config.MODEL_FILE).name
    html += f"<ul><h2>Current</h2><ul><span class=\"accent\">{curr_model}</span></ul></ul>"
    html += "<ul><h2>Available <form style=\"display: inline;\" method=\"POST\" action=\"model_reload\"><button type=\"submit\">&#10227;</button></form></h2><ul>"
    if len(CUSTOM_MODELS) == 0:
        html += "<i>none</i>"
    else:
        html += "<form method=\"POST\" action=\"model_switch\" style=\"display: inline\"\">"
        html += "<select name=\"model\"\">"
        for m in CUSTOM_MODELS:
            if m != curr_model:
                html += "<option"
                html += f">{m}</option>"
        html += "</select> <button type=\"submit\" onclick=\"return confirm('Switch model?')\">Switch</button></form>"
            
    html += "</ul><h2>Train</h2><ul>"
    html += "<form method=\"POST\" action=\"/model_train\"><button type=\"submit\">Train</button></form></ul>"
    html += "</ul>"
    html += "</div>"

    html += "<div class=\"maincard\">"
    html += "<h1>Labels</h1><ul><h2>Add</h2><ul><form method=\"POST\" action=\"/label_add\">New label: <input name=\"label\"> <button type=\"submit\">Add Label</button></form></ul>"
    html += "<h2>Supply</h2><ul><form method=\"POST\" action=\"/label_supply\" enctype=\"multipart/form-data\"><input type=\"file\" name=\"file\"><br>start at <input style=\"width: 40px\" name=\"start\" value=\"0\"> seconds as "
    html += make_label_select() + " <button type=\"submit\">Upload</button></form></ul>"

    html += "<h2>Test</h2><ul><form method=\"POST\" action=\"/label_test\" enctype=\"multipart/form-data\"><input type=\"file\" name=\"file\"><br>"
    html += "start at <input style=\"width: 40px\" name=\"start\" value=\"0\"> seconds <button type=\"submit\">Upload</button></form></ul>"
    
    html += "</ul>"
    html += "</div>"


    html += "<div class=\"maincard\">"
    html += "<h1>Bulk Actions</h1>"
    html += f"<ul><h2>Delete Unlabeled</h2>"
    html += "<form method=\"POST\" action=\"detections_delete\" onsubmit=\"return confirm('Are you sure you wish to bulk delete?')\">Start at <input name=\"start\" placeholder=\"2025-01-01T01:23\"> and end at <input name=\"stop\" placeholder=\"2025-01-01T01:23\"> <button type=\"submit\">Delete</button></form>"
    
    html += "</div>"

    html += "</div>"
    conn.close()

    return make_page(title = "Dashboard", content = html)

@app.route("/web_assets/<path:filename>")
def assets(filename):
    return send_from_directory("web_assets", filename)

@app.route("/recordings/<path:filename>")
def files(filename):
    return send_from_directory(heket_config.OUT_DIR, filename)

@app.route("/enrichment/<path:filename>")
def enrichment_files(filename):
    return send_from_directory(os.path.join(heket_config.DATA_DIR, "cache", "enrichment"), filename)

@app.route("/api/detections/<detectionId>/slices", methods=["GET"])
def detection_slices_get(detectionId):
    detectionId = int(detectionId)
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    SELECT slice_id, prediction, confidence, labeled, curated, offset, duration from detection_slices where detection_id = ?
    """,[detectionId])

    results = []
    rows = cur.fetchall()
    for r in rows:
            results.append( {"slice_id": r[0], "offset": r[5], "duration": r[6], "prediction": r[1], "confidence": r[2], "labeled": r[3], "curation": r[4]} )

    cur.execute("""SELECT duration from detections where id = ? """,[detectionId])
    rows = cur.fetchall()

    result = {"duration": rows[0][0], "slices": results}

    return result

@app.route("/api/record_definition/<rec_def_id>", methods=["PATCH"])
def record_definitions_update(rec_def_id):
    rec_def_id = int(rec_def_id)
    data = request.get_json()
    #print(data)
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""update record_definitions set active = ? where record_def_id = ?""",[data["active"], rec_def_id])
    conn.commit()

    return {}

@app.route("/api/record_definition/<rec_def_id>", methods=["GET"])
def record_definitions_get(rec_def_id):
    rec_def_id = int(rec_def_id)
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""SELECT record_def_id, name, definition from record_definitions where record_def_id = ?""",[rec_def_id])
    row = cur.fetchone()

    res = {}
    if row is not None:
        res = {"record_def_id": row[0], "name": row[1], "definition": json.loads(row[2])}

    #print(res)
    return res

@app.route("/api/record/<recordId>", methods=["GET"])
def record_get(recordId):
    rec_def_id = int(recordId)
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""SELECT d.record_def_id, d.name, d.definition, r.data, r.observed_ts from record_definitions d inner join records r on d.record_def_id = r.record_def_id and r.record_id = ?""",[recordId])
    row = cur.fetchone()

    res = {}
    if row is not None:
        res = {"record_id": recordId, "observed_ts": row[4], "observed": turtlepond.dates.epoch_to_local(epoch=row[4], format="%Y-%m-%dT%H:%M:%S"), "record": {"definition": json.loads(row[2]), "definition_id": row[0]}, "data": json.loads(row[3])}

    #print("res is", res)
    return res

@app.route("/api/record", methods=["POST"])
def record_create():
    data = request.get_json()

    sourceId = None
    record_def_id = None
    record_id = None

    sourceId = data["source_id"]
    record_def_id = data["record_definition_id"]
    record_id = data["record_id"]

    #print(sourceId, record_def_id, data)

    conn = get_db()
    cur = conn.cursor()

    if record_id is not None:
        cur.execute("""update records set modified_ts = ?, data=?, observed_ts = ? where record_id = ?""",[turtlepond.dates.get_epoch(),json.dumps(data["record"]), turtlepond.dates.isodate_to_epoch(data["observed"],tz=data["timezone"]), record_id])
    else:
        cur.execute("""insert into records (record_def_id, source_id, created_ts, observed_ts, data) values (?,?,?,?,?)""",
                    [record_def_id,sourceId,turtlepond.dates.get_epoch(), turtlepond.dates.isodate_to_epoch(data["observed"], tz=data["timezone"]),json.dumps(data["record"])])
        record_id = cur.lastrowid
    conn.commit()

    return {"record_id": record_id}

@app.route("/api/records", methods=["GET"])
def records_get():
    sourceId = request.args.get("source_id", default=None, type=int)

    conn = get_db()
    cur = conn.cursor()

    sql = "select r.observed_ts, r.data, r.record_id, d.jmes_succinct, d.name from records r inner join record_definitions d on r.record_def_id = d.record_def_id where "
    if sourceId is None:
        sql += "source_id is null"
        cur.execute(sql)
    else:
        sql += "source_id = ?"
        cur.execute(sql, [sourceId])
    
    res = []
    for r in cur.fetchall():
        res.append( {"created_ts": r[0], "created_datetime": turtlepond.dates.epoch_to_local(r[0]), "line": jmespath.search(r[3], json.loads(r[1])), "record_id": r[2], "name": r[4]})

    return res

@app.route("/api/record/<recordId>", methods=["DELETE"])
def record_delete(recordId):
    recordId = int(recordId)

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""delete from records where record_id = ?""", [recordId])
    conn.commit()

    return {}

def dict_to_tsv(records):
    output = io.StringIO(newline="")

    writer = csv.DictWriter(
        output,
        fieldnames=records[0].keys(),
        delimiter="\t",
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL
    )

    writer.writeheader()
    for record in records:
        writer.writerow(record)

    return output.getvalue()

@app.route("/api/detections/export", methods=["POST"])
def detections_export():
    data = request.get_json()

    DWC_NS = "http://rs.tdwg.org/dwc/terms/"

    LICENSE_MAP = {
        "CC0 1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
        "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
        "CC BY-NC 4.0": "https://creativecommons.org/licenses/by-nc/4.0/",
        "All rights reserved": "All rights reserved"
    }

    occs = []
    multi = []

    for r in data["detections"]:
        dataGen = None
        detection = detection_get(r["detectionId"])
        if data["meta_data"]["location"] == "Excluded":
            detection["latitude"] = None
            detection["longitude"] = None
            dataGen = "GPS coordinates withheld"
        elif data["meta_data"]["location"] == "Generalized":
            detection["latitude"] = heket_common.obscure_gps_coordinate(detection["latitude"])
            detection["longitude"] = heket_common.obscure_gps_coordinate(detection["longitude"])
            dataGen = "Rounded GPS coordinates to 1 decimal place"

        print(detection)
        row = {"occurrenceID": 'urn:uuid:' + str(uuid.uuid4()), "basisOfRecord": "MachineObservation", "scientificName": r["scientific_name"], "vernacularName": r["common_name"], "eventDate": datetime.fromtimestamp(detection["ts"], tz=timezone.utc).isoformat().replace("+00:00", "Z"),
               "decimalLatitude":detection["latitude"], "decimalLongitude":detection["longitude"], "geodeticDatum": "WGS84", "locationID": detection["source"], "samplingProtocol": "Passive acoustic monitoring", "occurrenceStatus": "present",
               "identificationVerificationStatus": r["verification"], "occurrenceRemarks": r["remarks"], "dataGeneralizations": dataGen}
        print(row)
        occs.append(row)
        row = {"coreid": row["occurrenceID"], "identifier": 'urn:uuid:' + str(uuid.uuid4()), "type": "Sound", "format": "audio/wav", "accessURI":"media/" + detection["file"],"description":"Original " + str(detection["duration"]) + " second acoustic detection segment",
               "creator": data["meta_data"]["creator"], "license": LICENSE_MAP[data["meta_data"]["license"]]}
        multi.append(row)
        print(row)

    occurrence_tsv = dict_to_tsv(occs)
    multimedia_tsv = dict_to_tsv(multi)

    print(occurrence_tsv)
#{'meta_data': {'license': 'CC BY-NC 4.0', 'location': 'Precise', 'creator': 'a1', 'contact': 'b2', 'orcid': 'c3'}, 'detections': [{'detectionId': '8624', 'common_name': 'American Bullfrog', 'scientific_name': 'Lithobates catesbeianus', 'remarks': '', 'verification': 'Unverified'}]}
#{'detectionId': '8624', 'labels': [{'label': 'american_bullfrog', 'species': 'Lithobates catesbeianus', 'common_name': 'American Bullfrog'}], 'ts': 1796943760, 'ts_formatted': 'Thu Dec 10 23:02:40 2026', 'file': '1_20261210_230240.wav', 'shareable': [], 'shared': [], 'slices': {15951: {'offset': 0.0, 'duration': 15.0, 'labeled': None}}, 'latitude': 39.82595301257835, 'longitude': -75.0611624183685}

    root = ET.Element("archive", {
        "xmlns": "http://rs.tdwg.org/dwc/text/",
        "metadata": "eml.xml"
    })

    core = ET.SubElement(root, "core", {
        "encoding": "UTF-8",
        "fieldsTerminatedBy": r"\t",
        "linesTerminatedBy": r"\n",
        "fieldsEnclosedBy": '"',
        "ignoreHeaderLines": "1",
        "rowType": DWC_NS + "Occurrence"
    })

    files = ET.SubElement(core, "files")
    ET.SubElement(files, "location").text = "occurrence.txt"

    ET.SubElement(core, "id", {
        "index": str(list(occs[0]).index("occurrenceID"))
    })

    for index, field in enumerate(occs[0]):
        ET.SubElement(core, "field", {
            "index": str(index),
            "term": DWC_NS + field
        })

    DC_NS = "http://purl.org/dc/terms/"
    AC_NS = "http://rs.tdwg.org/ac/terms/"

    multimedia_terms = {
        "identifier": DC_NS + "identifier",
        "type": DC_NS + "type",
        "format": DC_NS + "format",
        "accessURI": AC_NS + "accessURI",
        "description": DC_NS + "description",
        "creator": DC_NS + "creator",
        "license": DC_NS + "license"
    }

    extension = ET.SubElement(root, "extension", {
        "encoding": "UTF-8",
        "fieldsTerminatedBy": r"\t",
        "linesTerminatedBy": r"\n",
        "fieldsEnclosedBy": '"',
        "ignoreHeaderLines": "1",
        "rowType": AC_NS + "Multimedia"
    })

    files = ET.SubElement(extension, "files")
    ET.SubElement(files, "location").text = "multimedia.txt"

    ET.SubElement(extension, "coreid", {
        "index": str(list(multi[0]).index("coreid"))
    })

    for index, field in enumerate(multi[0]):
        if field != "coreid":
            ET.SubElement(extension, "field", {
                "index": str(index),
                "term": multimedia_terms[field]
            })
            
    ET.indent(root, space="    ")
    meta_xml = ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True
    )

    # Map these to Heket
    creator = data["meta_data"]["creator"]
    email = data["meta_data"]["contact"]
    orcid = data["meta_data"]["orcid"]
    license_uri = LICENSE_MAP[data["meta_data"]["license"]]
    license_name = data["meta_data"]["license"]

    publication_date = datetime.now(timezone.utc).date().isoformat()

    EML_NS = "https://eml.ecoinformatics.org/eml-2.2.0"
    XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

    ET.register_namespace("eml", EML_NS)
    ET.register_namespace("xsi", XSI_NS)

    root = ET.Element(f"{{{EML_NS}}}eml", {
        "packageId": occs[0]["occurrenceID"],
        "system": "Heket",
        f"{{{XSI_NS}}}schemaLocation": (
            f"{EML_NS} "
            f"{EML_NS}/eml.xsd"
        )
    })
    dataset = ET.SubElement(root, "dataset")

    # Title
    ET.SubElement(dataset, "title").text = (
        f"Heket Acoustic Observation - "
        f"{occs[0]['scientificName']} - "
        f"{occs[0]['eventDate'][:10]}"
    )

    # Creator
    element = ET.SubElement(dataset, "creator")
    ET.SubElement(element, "organizationName").text = creator

    if email:
        ET.SubElement(element, "electronicMailAddress").text = email

    if orcid:
        ET.SubElement(element, "userId", {
            "directory": "https://orcid.org"
        }).text = orcid

    # Publication date and language
    ET.SubElement(dataset, "pubDate").text = publication_date
    ET.SubElement(dataset, "language").text = "eng"

    # Abstract
    abstract = ET.SubElement(dataset, "abstract")
    ET.SubElement(abstract, "para").text = (
        "An acoustic observation exported from Heket, "
        "a passive acoustic monitoring and classification platform. "
        "The archive contains occurrence metadata and the "
        "associated acoustic recording."
    )

    # Keywords
    keywords = ET.SubElement(dataset, "keywordSet")

    for keyword in (
        "Bioacoustics",
        "Passive acoustic monitoring",
        occs[0]["scientificName"]
    ):
        ET.SubElement(keywords, "keyword").text = keyword

    # Intellectual rights
    rights = ET.SubElement(dataset, "intellectualRights")

    ET.SubElement(rights, "para").text = (
        f"{license_name}: {license_uri}"
        if license_uri != license_name
        else license_name
    )

    # Contact
    contact = ET.SubElement(dataset, "contact")
    ET.SubElement(contact, "organizationName").text = creator

    if email:
        ET.SubElement(contact, "electronicMailAddress").text = email

    # Methods
    methods = ET.SubElement(dataset, "methods")
    step = ET.SubElement(methods, "methodStep")
    description = ET.SubElement(step, "description")

    ET.SubElement(description, "para").text = (
        "Acoustic recordings were acquired through passive "
        "acoustic monitoring and processed using Heket's "
        "acoustic classification pipeline. The associated "
        "occurrence record describes the exported detection."
    )

    # Serialize
    ET.indent(root, space="    ")

    eml_xml = ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True
    )

    archive = io.BytesIO()

    with zipfile.ZipFile(
        archive, "w", compression=zipfile.ZIP_DEFLATED
    ) as z:
        z.writestr("meta.xml", meta_xml)
        z.writestr("eml.xml", eml_xml)
        z.writestr("occurrence.txt", occurrence_tsv)
        z.writestr("multimedia.txt", multimedia_tsv)
        for r in multi:
            z.write(os.path.join(heket_config.REC_DIR,"processed",Path(r["accessURI"]).name), arcname=r["accessURI"])

    archive.seek(0)

    data = data["meta_data"]
    sticky = {"dwc_license": data["license"], "dwc_location_disclosure": data["location"], "dwc_creator": data["creator"], "dwc_contact": data["contact"],
              "dwc_orcid": data["orcid"]}

    update_dwc_defaults(sticky)

    return send_file(
        archive,
        mimetype="application/zip",
        as_attachment=True,
        download_name="heket-observation.zip"
    )

@app.route("/api/heket", methods=["GET"])
def heket_get():
    conn = get_db()
    cur = conn.cursor()

    res = {}
    cur.execute("""SELECT record_def_id, name from record_definitions where active = ? and scope = ?""", [1,"heket"])
    rows = cur.fetchall()
    records = []
    for r in rows:
        records.append({"record_def_id": r[0], "name": r[1]})
    res["record_types"] = records

    return res

@app.route("/api/sources/<sourceId>", methods=["GET"])
def sources_get(sourceId):
    sourceId = int(sourceId)
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""SELECT source_id, name, type from sources where source_id = ?""",[sourceId])
    row = cur.fetchone()

    res = {}
    if row is not None:
        res = {"source_id": row[0], "name": row[1], "type": row[2]}

        # todo: change me out
        cur.execute("""SELECT record_def_id, name from record_definitions where active = ? and scope = ?""", [1,"source"])
        rows = cur.fetchall()
        records = []
        for r in rows:
            records.append({"record_def_id": r[0], "name": r[1]})
        res["record_types"] = records

    return res

@app.route("/api/detections/<detectionId>/slice/<sliceId>", methods=["PATCH"])
def detection_slices_update(detectionId,sliceId):
    detectionId = int(detectionId)
    sliceId = int(sliceId)

    if "label" in request.form:
        label = request.form["label"]
        conn = get_db()
        cur = conn.cursor()

        cur.execute("""select ds.duration, ds.labeled, d.file, ds.offset from detections d join detection_slices ds on d.id = ds.detection_id where slice_id = ?""", [sliceId])
        row = cur.fetchone()
        duration = row[0]
        if row[1] is not None and len(row[1]) > 0:
            del_file = heket_common.slice_to_filename(label=row[1], file=row[2], duration=row[0], offset=row[3])
            print("Del file", del_file)
            heket_common.delete_file( del_file )

        new_file, dst_path = heket_common.slice_to_filename(label=label, file=row[2], duration=row[0], offset=row[3])
        src_file = os.path.join(heket_config.OUT_DIR, row[2])
        cmd = 'ffmpeg -y -i ' + src_file + ' -ss ' + str(row[3]) + ' -t ' + str(heket_config.SLICE_TIME) + ' ' + new_file
        print("Cmd:", cmd)
        os.makedirs(dst_path, exist_ok=True)
        subprocess.check_output(cmd, shell=True).decode('utf-8')

        cur.execute("""update detection_slices set labeled = ? where slice_id = ? """,[label,sliceId])

        conn.commit()
        simple_notify("Slice labeled")

    if "curation" in request.form:
        curation = request.form["curation"]
        if len(curation) > 0:
            curation = int(curation)
        else:
            curation = None
        conn = get_db()
        cur = conn.cursor()

        cur.execute("""update detection_slices set curated = ? where slice_id = ?""", [curation, sliceId])

        conn.commit()
        simple_notify("Slice curated")

    return {}

@app.route("/label_add", methods=["POST"])
def label_add():
    label = request.form["label"]

    if len(label) == 0:
        return redirect(url_for("index"))

    print(f"Adding new label: {label}")
    os.makedirs( os.path.join(heket_config.LABELED_DIR, label), exist_ok=True)

    update_labels()
    
    flash("Label added")
    return redirect(url_for("index"))

@app.route("/label_supply", methods=["POST"])
def label_supply():
    file = request.files["file"]
    label = request.form["label"]
    start = request.form["start"]
    
    if file.filename == '':
        flash("Manual labeling needed file")
        return redirect(url_for("index"))
        
    if len(label) == 0:
        flash("Manual labeling needed label.")
        return redirect(url_for("index"))
    
    if len(start) == 0:
        flash("Manual labeling needed start.")
        return redirect(url_for("index"))

    res = prepare_audio_file(file, start)

    if "trimmed_file" in res and res["trimmed_file"] is not None:
        dst, dst_path = heket_common.slice_to_filename(label=label,file=Path(res["trimmed_file"]).name,duration=heket_config.SLICE_TIME,offset=start)
        #dst = os.path.join(heket_config.LABELED_DIR, label, Path(res["trimmed_file"]).name)
        print("Moving " + res["trimmed_file"] + " to " + dst)
        heket_common.move_file(res["trimmed_file"], dst)
        flash("Added new sample to " + label)
    else:
        flash("Error producing labeled file")

    return redirect(url_for("index"))

@app.route("/label_test", methods=["POST"])
def label_test():
    file = request.files["file"]
    start = request.form["start"]
    
    if file.filename == '':
        flash("Manual labeling needed file")
        return redirect(url_for("index"))
        
    if len(start) == 0:
        flash("Manual labeling needed start.")
        return redirect(url_for("index"))

    res = prepare_audio_file(file, start)
    if "trimmed_file" in res and res["trimmed_file"] is not None:
        pred_result = None
        try:
            out = subprocess.check_output(sys.executable + ' heket_predict.py ' + res["trimmed_file"], shell=True).decode('utf-8').splitlines()[-1]
            pred_result = json.loads(out)
        except Exception as e:
            print(f"Error running predictor: {e}")

        heket_common.delete_file(res["trimmed_file"])
        
        if pred_result is not None:
            flash("Prediction is " + pred_result["prediction"] + " at " + str(pred_result["confidence"]))
        else:
            flash("Error producing prediction")
    else:
        flash("Error producing prediction")
    return redirect(url_for("index"))

def prepare_audio_file(file, start = 0):
    os.makedirs(heket_config.UPLOAD_DIR, exist_ok=True)
    
    new_filename = os.path.join(heket_config.UPLOAD_DIR, "upload_" + datetime.now().strftime("%Y%m%d_%H%M%S") + Path(file.filename).suffix)
    
    print("Uploaded file to", new_filename)
    file.save(new_filename)
    trimmed_file = os.path.join(heket_config.UPLOAD_DIR, "trimmed_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".wav")
    
    ok = False
    try:
        cmd = 'ffmpeg -i ' + new_filename + ' -ss ' + str(start) + ' -t ' + str(heket_config.SLICE_TIME) + ' -ac 1 -ar ' + str(heket_config.SAMPLE_RATE) + ' ' + trimmed_file
        print("Cmd:", cmd)
        subprocess.check_output(cmd, shell=True).decode('utf-8')
        ok = True
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

    if ok and Path(trimmed_file).exists:
        print("Created trimmed file", trimmed_file)
    else:
        heket_common.delete_file(trimmed_file)
        trimmed_file = None

    heket_common.delete_file(new_filename)
        
    return {"trimmed_file": trimmed_file}
    
@app.route("/model_reload", methods=["POST"])
def model_reload():
    update_models()
    
    flash("Model list reloaded")
    return redirect(url_for("index"))

def window_datetime( dt ):
    date = turtlepond.dates.isodate_to_epoch(dt)

    #return [date - 1 - int(heket_config.SEGMENT_TIME / 2),date + 1 + int(heket_config.SEGMENT_TIME / 2)]
    return [date - 1 - 15,date + 1 + int(15)]

@app.route("/detections_delete", methods=["POST"])
def detections_delete():
    start = request.form["start"]
    stop = request.form["stop"]

    start_id = 0
    stop_id = 0
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select min(id) from detections where recorded_ts > ? and recorded_ts < ?""", window_datetime(start))
    rows = cur.fetchall()

    if len(rows) > 0 and rows[0][0] is not None:
        start_id = rows[0][0]

    cur.execute(f"""select max(id) from detections where recorded_ts > ? and recorded_ts < ?""", window_datetime(stop))
    rows = cur.fetchall()

    if len(rows) > 0 and rows[0][0] is not None:
        stop_id = rows[0][0]

    if stop_id != 0 and start_id != 0:
        cur.execute(f"""SELECT d.id FROM detections d WHERE d.id >= ? AND d.id <= ? AND 
            NOT EXISTS ( SELECT 1  FROM detection_slices ds WHERE ds.detection_id = d.id  AND ds.labeled IS NOT NULL)""", [start_id, stop_id])
        
        rows = cur.fetchall()
        
        recs = []
       
        for r in rows:
            recs.append(r[0])

        detection_delete( recs )

        flash(f"Deleting unlabeled events between {start_id} and {stop_id}")
    else:
        flash("Unable to bulk delete; one or more of the parameters aren't present")

    conn.close()
    return redirect(url_for("index"))

def detection_delete( recs ):
    conn = get_db()
    cur = conn.cursor()

    to_delete = []
    slices_delete = []
    for detection_id in recs:
        cur.execute(f"""select id, file from detections where id = ?""", [detection_id])
        rows = cur.fetchall()
        if len(rows) > 0:
            to_delete.append( {"id": rows[0][0], "file": rows[0][1]} )

        #clean up slices
        cur.execute(f"""select d.file, ds.labeled, ds.offset, ds.duration, ds.labeled from detections d join detection_slices ds on d.id = ds.detection_id where d.id = ?""", [detection_id])
        rows = cur.fetchall()
        for r in rows:
            if r[4]:
                file, path = heket_common.slice_to_filename(label=r[1],file=r[0],duration=r[3],offset=r[2])
                heket_common.delete_file(file)
            cur.execute(f"""delete from detection_slices where detection_id = ?""", [detection_id])

    for d in to_delete:
        #delete the source file
        heket_common.delete_file(os.path.join(heket_config.OUT_DIR, d["file"]))

        #delete db record
        cur.execute(f"""delete from detections where id = ?""", [d["id"]])

    conn.commit()
    conn.close()

@app.route("/api/detection/<detectionId>/share", methods=["POST"])
def detection_share(detectionId):
    global SHARES_IN_PROGRESS

    data = request.get_json()

    detectionId = int(detectionId)

    print("Send detection", detectionId, "to",data["recipients"])
    detection = detection_get(detectionId)
    #verify all recipients are valid
    for recip in data["recipients"]:
        if not any(d["value"] == recip for d in detection["shareable"]):
            abort(400)

    if len(data["recipients"]) == 0:
        abort(400)        

    if "label" not in data:
        abort(400)

    label = data["label"]
    share_cfg = share_conf()

    simple_notify("Sharing detection...")
    for recip in data["recipients"]:
        SHARES_IN_PROGRESS[f"{recip}-{str(detectionId)}"] = turtlepond.dates.get_epoch()
        threading.Thread(target=share_cfg[recip]["share_fn"], kwargs={"detectionId": detectionId, "label": label, "detection": detection}, daemon=True).start()

    return {"status": True}

def share_turtlepond(detectionId=None,label=None,sliceId=None,detection=None,bulk=False):
    if detectionId is None and sliceId is None:
        return False
    
    if detection is None:
        return False

    if sliceId is not None:
        #detectionId is rewritten
        #def slice_to_filename(label=None, file=None, duration=None, offset=None):
        file, path = heket_common.slice_to_filename(label=detection["slices"][sliceId]["labeled"], 
                                              duration=detection["slices"][sliceId]["duration"],
                                              offset=detection["slices"][sliceId]["offset"],
                                              file=detection["file"])
        label = detection["slices"][sliceId]["labeled"]
        #detectionid is actually the detectionid, offset and duration
    else:
        file = os.path.join(heket_config.OUT_DIR, detection["file"])
        #detectionid is simply the detectionid

    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select latin_name from class_metadata where label_name = ?""",[label])
    row = cur.fetchone()
    if row is None:
        species = None
    else:
        species = row[0]

    if not os.path.isfile(file):
        return False

    provider = "turtlepond"
    with open(file, "rb") as f:
        files = {"audio": f}
        #FIXME
        form_data = {"record": detectionId, "utc_ts": detection["ts"], "latitude": heket_common.obscure_gps_coordinate(detection["latitude"]),
                      "longitude": heket_common.obscure_gps_coordinate(detection["longitude"]), "species": species, "label": label}
        response = requests.post(heket_config.TURTLEPOND + "share/turtlepond", data=form_data, files=files, headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})

    if response.status_code == 200:
        resp = response.json()
        if not bulk:
            simple_notify(f"TurtlePond.us accepted clip {str(resp['id'])}")
        share_record(record=detectionId,provider=provider,providerId=str(resp["id"]))
        return True, response.json()
    else:
        share_clear_in_progress(provider=provider, record=detectionId)
        return False

@app.route("/share_turtlepond_bulk", methods=["POST"])
def share_turtlepond_bulk():
    clip_count = int(request.form["clip_count"])
    label = request.form["label"]
    req = request.form["route"]

    threading.Thread(target=share_turtlepond_bulk_thread, kwargs={"label": label, "max_count": clip_count}, daemon=True).start()
    flash(f"Beginning bulk share of {clip_count} {label} labeled detections to TurtlePond")
    return redirect(req)

def share_turtlepond_bulk_thread(label=None, max_count=0):
    global SHARES_IN_PROGRESS
    time.sleep(3)

    conn = get_db()
    cur = conn.cursor()

    # this right here is an issue... we want to create the share id 
    cur.execute(f"""select ds.slice_id, ds.detection_id, ds.detection_id || ':' || ds.offset || ':' || ds.duration as record from detection_slices ds left join detection_shares s 
                    on record = s.shared where ds.duration >= ?  -.1 and ds.duration <= ? + .1 and ds.labeled= ?
                     and s.shared is null order by random() limit ?""", [heket_config.SLICE_TIME,heket_config.SLICE_TIME,label, max_count])
    rows = cur.fetchall()
    count = 0

    for r in rows:
        SHARES_IN_PROGRESS[f"turtlepond-{str(r[2])}"] = turtlepond.dates.get_epoch()
        share_turtlepond(sliceId=r[0], detectionId=r[2], detection=detection_get(r[1]), bulk=True)
        count = count + 1
        if count % 5 == 0:
            simple_notify(f"Shared {str(count)} out of a max of {str(max_count)} {label} clips")

    simple_notify(f"Bulk share of {str(count)} {label} clips complete")

def share_inaturalist(detectionId=None,detection=None,label=None):
    if detectionId is None or detection is None:
        return False

    time.sleep(3)

    file = os.path.join(heket_config.OUT_DIR, detection["file"])
    if not os.path.isfile(file):
        return False

    conn = get_db()
    cur = conn.cursor()

    cur.execute(f"""select latin_name from class_metadata where label_name = ?""",[label])
    row = cur.fetchone()
    if row is None:
        return False

    species = row[0]

    provider = "inaturalist"
    with open(file, "rb") as f:
        files = {"audio": f}
        #FIXME
        form_data = {"detection_id": detectionId, "utc_ts": detection["ts"], "latitude": detection["latitude"], "longitude": detection["longitude"], "species": species}
        response = requests.post(heket_config.TURTLEPOND + "share/inaturalist", data=form_data, files=files, headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})

    if response.status_code == 200:
        resp = response.json()
        simple_notify(f"iNaturalist accepted observation {str(resp['id'])}")
        share_record(record=detectionId,provider=provider,providerId=str(resp["id"]))
        return True, response.json()
    else:
        share_clear_in_progress(provider=provider, record=detectionId)
        return False

def share_record(record=None,provider=None,providerId=None):
    conn = get_db()
    cur = conn.cursor()

    cur.execute(f"""insert into detection_shares (provider, provider_id, shared, share_ts) values (?,?,?,?)""",[provider,providerId,str(record),turtlepond.dates.get_epoch()])
    conn.commit()
    share_clear_in_progress(provider=provider, record=record)

def share_clear_in_progress(provider, record):
    global SHARES_IN_PROGRESS
    SHARES_IN_PROGRESS.pop(f"{provider}-{str(record)}", None)

@app.route("/api/detection/<detectionId>", methods=["GET"])
def detection_get(detectionId):
    global CAPS
    global SHARES_IN_PROGRESS
    conn = get_db()
    cur = conn.cursor()

    rec = int(detectionId)

    cur.execute(f"""SELECT detections.id, detections.recorded_ts, file, sources.lat, sources.lon, sources.name, detections.duration FROM detections 
        join sources on detections.source_id = sources.source_id
        WHERE detections.id = ?""",[detectionId])

    rows = cur.fetchall()

    cur.execute(f"""select distinct coalesce(labeled, prediction), cmd.latin_name, cmd.common_name from detection_slices ds left join class_metadata cmd on cmd.label_name = coalesce(labeled, prediction) where detection_id = ? order by labeled""", [detectionId])
    rows2 = cur.fetchall()
    labels = []
    for r in rows2:
        labels.append({"label": r[0], "species": r[1], "common_name": r[2]})

    cur.execute(f"""select slice_id, offset, duration, labeled from detection_slices where detection_id = ? order by labeled""", [detectionId])
    rows2 = cur.fetchall()
    slices = {}
    for r in rows2:
        slices[r[0]] = {"offset": r[1], "duration": r[2], "labeled": r[3]}

    shareable = []
    share_cfg = share_conf()

    shared = []
    cur.execute(f"""SELECT provider, provider_id from detection_shares where shared = ?""", [str(detectionId)])
    rows3 = cur.fetchall()
    for r in rows3:
        shared.append({"provider": r[0], "name": share_cfg[r[0]]["name"], "id": r[1], "url": share_cfg[r[0]]["url"](r[1])})

    if CAPS is not None:
        for k in share_cfg.keys():
            if k in CAPS and f"{k}-{str(detectionId)}" not in SHARES_IN_PROGRESS and not any(d.get("provider") == k for d in shared):
                shareable.append( {"name": share_cfg[k]["name"], "value": k, "warning": share_cfg[k]["privacy_warning"], "class": share_cfg[k].get("class","")})

    result = {"detectionId": detectionId, "labels": labels, "ts": rows[0][1], "ts_formatted": turtlepond.dates.epoch_to_local(rows[0][1]),
             "file": rows[0][2], "shareable": shareable, "shared": shared, "slices": slices, "latitude": rows[0][3], "longitude": rows[0][4], "source": rows[0][5], "duration": rows[0][6]}

    return result

def share_conf():
    return {"inaturalist": {"provider": "inaturalist", "name": "iNaturalist", "url": lambda x: f"https://www.inaturalist.org/observations/{x}", "class": "share-requires-species",
                             "share_fn": share_inaturalist, "privacy_warning":"Includes the detection audio, date/time, precise latitude and longitude but with iNaturalist's geoprivacy `obscured` applied and reported species."},
            "turtlepond": {"provider": "turtlepond", "name": "TurtlePond.us", "url": lambda x: "", "share_fn": share_turtlepond,
                           "privacy_warning": "Includes the detection audio, date/time, obscured latitude and longitude (rounded to 1 decimal place), label and reported species."},
                    }

@app.route("/detection_delete", methods=["GET"])
def detection_delete_web():
    rec = int(request.args["id"])
    route = None
    if "route" in request.args:
        route = request.args["route"]
    
    detection_delete([rec])
    
    flash("Detection deleted")
    if route is None:
        return redirect(url_for("index"))
    else:
        return redirect(route)

@app.route("/model_switch", methods=["POST"])
def model_switch_web():
    model = request.form["model"]
    
    if len(model) == 0:
        return redirect(url_for("index"))

    model_switch(model)
    flash("Model switched")    
    return redirect(url_for("index"))

def model_switch(model):
    heket_config.save_config_value("HEKET_MODEL_FILE",os.path.join(heket_config.CUSTOM_MODEL_DIR, model))
    
    signal_pipeline()
    heket_config.reload()

@app.route("/source_ext_capture", methods=["GET"])
def source_pam_capture():
    threading.Thread(target=do_ext_dev_capture, daemon=True).start()
    return {}

def do_ext_dev_capture():
    ret_val = heket_audio_source.ExternalAudioSource.monitor_udev(timeout=30,fn=heket_audio_source.ExternalAudioSource.grab_parent)
    if ret_val is not None:
        #sse broadcast
        sse_publish(topic="ext_device_found",data={"device": ret_val})
    else:
        sse_publish(topic="ext_device_not_found")

    print("Done with source thread")

def sse_publish(topic="none",data={}):
    publish(f"event: {topic}\ndata: {json.dumps(data)}\n\n")

@app.route("/review_add", methods=["GET"])
def review_add():

    conn = get_db()
    cur = conn.cursor()
    cur.execute("select max(id) from detections")
    rows = cur.fetchall()
    detection_id = rows[0][0]
    
    cur.execute("""insert into reviews (detection_id, recorded) values (?,?)""", [detection_id, datetime.now().isoformat()])
    review_id = cur.lastrowid
    conn.commit()
    conn.close()
    
    simple_notify(f"Frog call noted. <a href=\"review_process?id={review_id}\">See it</a>.")
    return {}

def review_event_page(review_id=0, detection_id=0):
    conn = get_db()
    cur = conn.cursor()
    
    html = f"<h1>Review Event</h1><ul>"
    if review_id != 0:
        cur.execute("""select r.detection_id, r.recorded from reviews r where r.id = ?""", [review_id])
        rows = cur.fetchall()
        if len(rows) > 0:
            detection_id = rows[0][0]
            html += f"Reported: {rows[0][1]}<br>"
            print("Found detection_id", detection_id)

    if detection_id > 0:
        cur.execute("""select duration, d.id from detections d where d.id >= ? order by d.id asc limit 1""", [detection_id])
        rows = cur.fetchall()
        high = detection_id + int((2 * 60) / rows[0][0])
        low = detection_id - int((5 * 60) / rows[0][0])
        print("Latched d_id", rows[0][1])

        html += f"Detection sequence: {detection_id} ({low} &#x2192; {high})<br><br>"

        cur.execute("""SELECT
            d.id,
            d.recorded_ts,
            d.file,
            d.curated,
            w.temp_c,
            w.humidity,
            w.pressure_mb,
            w.rain_rate_mm,
            s.source_id
        FROM detections d
        LEFT JOIN weather w
            ON d.weather_id = w.weather_id
        join sources s
            on d.source_id = s.source_id        
        WHERE EXISTS (
            SELECT 1
            FROM detection_slices ds
            WHERE ds.detection_id = d.id
        )	
        and d.id >= ? and d.id <= ?
        ORDER BY d.recorded_ts DESC
        """, [low, high])

        rows = cur.fetchall()
        for r in rows:
            html += f"<li>"
            route = request.full_path
            #rewrite "frog button" pages to review pages so it doesn't keep creating
            #events
            if "review_process" not in route:
                route = url_for("review_process") + "?id=" + str(review_id)

            weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
            html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2],curated=r[3], source_id=r[8],
                                    weather = weather, route=route, slices=detection_get_slices(r[0]))
            html += "</li><br>"

        html += f"<br><form method=\"POST\" action=\"review_delete\"><input type=\"hidden\" name=\"id\" value=\"{review_id}\"><button type=\"submit\">Done with review</button></form>"
        html += "</ul>"
    else:
        return "Detection period is invalid"
    
    return html

@app.route("/class_save", methods=["POST"])
def class_save():
    class_name = request.form["label_name"]
    latin_name = request.form["latin_name"]
    common_name = request.form["common_name"]
    req = request.form["route"]
    notes = request.form["notes"]

    if "target" in request.form:
        target = 1
    else:
        target = 0

    class_id = None if "class_id" not in request.form  or len(request.form["class_id"]) == 0 else int(request.form["class_id"])

    conn = get_db()
    cur = conn.cursor()
    
    sql_parms = [class_name, latin_name, common_name, notes, target]
    if class_id is None:
        cur.execute("""INSERT INTO class_metadata (label_name, latin_name, common_name, notes, target) VALUES (?,?,?,?,?)""",sql_parms)
    else:
        sql_parms.append(class_id)
        cur.execute("""update class_metadata set label_name=?, latin_name=?, common_name=?, notes=?, target=? where class_id = ?""",sql_parms)
    
    cur.execute("""delete from class_enrichment where label_name = ?""", [class_name])
    conn.commit()
    conn.close()
    flash("Class specification saved")
    notify_pipeline("reload_targets")
    
    global NAME_CACHE
    NAME_CACHE = {}

    return redirect(req)

def pull_value(var, default):
    review_class = request.args["class"]
    sess_key = "class " + review_class
    
    if var in request.args and len(request.args[var]) > 0:
        return request.args[var]
    elif sess_key in session and var in session[sess_key]:
        return session[sess_key][var]
    else:
        return default

@app.route("/class_review", methods=["GET"])
def class_review():
    global CAPS
    review_class = request.args["class"]
    
    page = None
    labeled = None
    curated = None
    conf_min = None
    conf_max = None
    
    sess_key = "class " + review_class
    if sess_key not in session or not isinstance(session[sess_key], dict):
        session[sess_key] = {}

    page = int(pull_value("page", 1))
    labeled = pull_value("labeled", "B")
    curated = pull_value("curated", "B")
    conf_min = float(pull_value("conf_min",0.00))
    conf_max = float(pull_value("conf_max",1.00))
    session[sess_key]["page"] = page
    session[sess_key]["labeled"] = labeled
    session[sess_key]["curated"] = curated

    html = f"<h1>Review Class</h1><ul>"

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""SELECT
    COUNT(DISTINCT ds.detection_id) AS detection_count
    FROM detection_slices ds where COALESCE(ds.labeled, ds.prediction) = ?""",[review_class])
    detection_count = cur.fetchone()[0]

    cur.execute("""SELECT
    COUNT(DISTINCT ds.detection_id) AS labeled_count
    FROM detection_slices ds where ds.labeled = ?""",[review_class])
    labeled_count = cur.fetchone()[0]

    try:
        with os.scandir(heket_common.specs_to_directory(base_folder=os.path.join(heket_config.LABELED_DIR, "../", "contrib"), label=review_class, duration=heket_config.SLICE_TIME)) as entries:
            contrib_count = sum(1 for entry in entries if entry.is_file())
    except Exception:
        contrib_count = 0

    cur.execute("select class_id, label_name, latin_name, common_name, notes, target from class_metadata where label_name = ?", [review_class])
    rows = cur.fetchall()
    
    vals = {"id": "", "label_name": "", "latin_name": "", "common_name": "", "notes": "", "target": 0}
    if len(rows) >= 1:
        vals["id"] = rows[0][0]
        vals["label_name"] = rows[0][1]
        vals["latin_name"] = rows[0][2]
        vals["common_name"] = rows[0][3]
        vals["notes"] = rows[0][4]
        vals["target"] = rows[0][5]

    html += "<fieldset class=\"collapsible collapsed\" style=\"width: 600px\"><legend>Class Specifics</legend><div class=\"fieldset-content\"><form method=\"POST\" action=\"class_save\">"
    html += f"<input type=\"hidden\" name=\"class_id\" value=\"{vals['id']}\">"
    html += f"<input type=\"hidden\" name=\"route\" value=\"{request.full_path}\">"
    html += f"Detections: {detection_count:,}<br>Labeled: {labeled_count:,}<br>Contributed: {contrib_count:,}<br><br>"
    html += f"Target class: <input type=\"checkbox\" name=\"target\" {'checked' if vals['target'] == 1 else ''} value=\"target\"><br><br>"
    html += f"Label Name:<br><input readonly name=\"label_name\" value=\"{review_class}\"><br><br>"
    html += f"Latin Name:<br><input name=\"latin_name\" value=\"{ vals['latin_name'] if vals['latin_name'] else ''}\"><br><br>"
    html += f"Common Name:<br><input name=\"common_name\" value=\"{ vals['common_name'] if vals['common_name'] else ''}\"><br><br>"
    html += f"Notes:<br><textarea name=\"notes\">{ vals['notes'] if vals['notes'] else ''}</textarea><br><br>"
    html += "<button type=\"submit\">Save</button>"
    html += "</form></div></fieldset>"

    if sharing_ok():
        html += "<fieldset class=\"collapsible collapsed\" style=\"width: 600px\"><legend>Bulk Share to TurtlePond.us</legend><div class=\"fieldset-content\"><form method=\"POST\" action=\"share_turtlepond_bulk\">"
        html += f"Help grow TurtlePond.us's frog and toad clip collection! Bulk share your labeled detections.<input type=\"hidden\" name=\"label\" value=\"{review_class}\"><br><br>"
        html += f"Max clip count:<br><input name=\"clip_count\" value=\"10\"><br>"
        html += f"<input type=\"hidden\" name=\"route\" value=\"{request.full_path}\">"
        html += "<small>&#9432; Each contribution includes the detection audio, date/time, latitude, longitude, label and reported species.</small><br><br>"
        html += "<button type=\"submit\">Share</button>"
        html += "</form></div></fieldset>"

    sql_pages = f"""SELECT count(*) FROM detections d WHERE  EXISTS (SELECT 1  FROM detection_slices ds  WHERE ds.detection_id = d.id and """
    sql_query = f"""SELECT d.id, d.recorded_ts, d.file, d.curated, w.temp_c, w.humidity, w.pressure_mb, w.rain_rate_mm, s.source_id FROM detections d LEFT JOIN weather w ON d.weather_id = w.weather_id
        join sources s
            on d.source_id = s.source_id
        WHERE EXISTS (SELECT 1
        FROM detection_slices ds  WHERE ds.detection_id = d.id and """
    
    sql_args = []

    if labeled == "Y":
        sql_query += "ds.labeled = ? "
        sql_args.append(review_class)
        sql_pages += "ds.labeled = ? "
    elif labeled == "N":
        sql_query += "ds.prediction = ? and labeled is null "
        sql_args.append(review_class)
        sql_pages += "ds.prediction = ? and labeled is null "
    else:
        sql_query += "((ds.labeled is null and ds.prediction = ? ) or (ds.labeled = ?)) "
        sql_args += [review_class, review_class]
        sql_pages += "((ds.labeled is null and ds.prediction = ? ) or (ds.labeled = ?)) "

    sql_query += "and ds.confidence >= ? and ds.confidence <= ? "
    sql_args += [conf_min, conf_max]
    sql_pages += "and ds.confidence >= ? and ds.confidence <= ? "

    if curated == "Y":
        sql_query += "and ds.curated is not null "
        sql_pages += "and ds.curated is not null "
    elif curated == "N":
        sql_query += "and ds.curated is null "
        sql_pages += "and ds.curated is null "

    limit = 25
    sql_pages += ")"
    cur.execute(sql_pages, sql_args)
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    sql_query += """) ORDER BY id DESC LIMIT ? offset ?"""
    sql_args += [limit, (page - 1) * limit]
    cur.execute(sql_query, sql_args)
        
    rows = cur.fetchall()
    
    filter_html = "<fieldset style=\"width: 350px;\"><legend>  Filters  </legend>"
    filter_html += f"<form style=\"display: inline\" method=\"GET\"><input type=\"hidden\" name=\"class\" value=\"{review_class}\">"
    filter_html += "Labeled: " + yes_no_both_dropdown("labeled", labeled, ['Yes','No','Both']) + "<br>"
    filter_html += "Curated: " + yes_no_both_dropdown("curated", curated, ['Yes','No','Both'])
    
    filter_html += f"<br>Confidence Min: <input name=\"conf_min\" value=\"{conf_min}\" style=\"width: 50px\"> Max: <input name=\"conf_max\" value=\"{conf_max}\" style=\"width: 50px\"><br>"
    filter_html += "<button type=\"submit\">Submit</button>"
    filter_html += "</form>" 
    filter_html += "</fieldset><br>"
    filter_html += "<li style=\"list-style-type: none;\">" 
    filter_html += paginate("class_review", "page", page, max_page) + "<br><br>"
    filter_html += "</li>"

    html += filter_html
    for r in rows:
        html += f"<li>"
        weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
        html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2], curated = r[3], weather = weather,
                                route=request.full_path, slices=detection_get_slices(r[0]), source_id=r[8],
                               slice_filter=lambda d: d["labeled"] == review_class or d["prediction"] == review_class)
        html += "</li><br>"

    html += "<li style=\"list-style-type: none;\">" + paginate("class_review", "page", page, max_page) + "</li>"
    html += "</ul>"

    return make_page(title = "Review Class", content = html)

def yes_no_both_dropdown(name, value, arr):
    
    html = f"<select onchange=\"this.form.submit()\" name=\"{name}\">"
    
    for opt in arr:
        html += f"<option value=\"{opt[0]}\""
        if value == opt[0]:
            html += " selected"
        html += f">{opt}</option>"
    html += "</select>"
    
    return html
    
@app.route("/review_process", methods=["GET"])
def review_process():
    review_id = 0
    detection_id = 0
    if "id" in request.args:
        review_id = int(request.args["id"])
    if "detection_id" in request.args:
        detection_id = int(request.args["detection_id"])

    html = review_event_page(review_id, detection_id)
    return make_page(title = "Review Event", content = html)

@app.route("/review_delete", methods=["POST"])
def review_delete():
    review_id = int(request.form["id"])

    if review_id != 0:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""delete from reviews where id = ?""", [review_id])
        conn.commit()
        conn.close()

        flash("Event deleted")
        
    return redirect(url_for("index"))

#obsolete
@app.route("/obs_curate", methods=["POST"])
def curate():
    rec = int(request.form["rec"])
    route = None
    if "route" in request.form:
        route = request.form["route"]
    curated = None
    if "curated" in request.form and len(request.form["curated"]) > 0:
        curated = int(request.form["curated"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""update detections set curated = ? where id = ?""", [curated, rec])
    conn.commit()
    conn.close()

    flash("Detection curated")
    if route is None:
        return redirect(url_for("index"))
    else:
        return redirect(route)
    
@app.route("/review_manual", methods=["POST"])
def review_manual():
    time = request.form["time"]

    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select min(id) from detections where recorded_ts > ? and recorded_ts < ?""", window_datetime(time))
    rows = cur.fetchall()
    html = "<h1>Event Creation</h1><ul>"
    if len(rows) > 0 and rows[0][0] is not None:
        detection_id = rows[0][0]
        cur.execute("""insert into reviews (detection_id, recorded) values (?,?)""", [detection_id, time])
        conn.commit()
        html += "&#9989; The event was found and created."

        cur.execute("""SELECT last_insert_rowid()""")
        review_id = cur.lastrowid
        conn.commit()
        conn.close()
        
        html += " The review will start at detection Id " + str(rows[0][0]) + ".</ul>"
        html += review_event_page(review_id)
        return make_page(title = "Review noted", content = html)

    else:
        html += "&#128683; The database had no recordings at that time. Double check your input."
    
    html += "</ul>"
    
    conn.close()
       
    return make_page(title = "Manual review creation", content = html)

@app.route("/spectrogram/<path:id>")
def spectrogram(id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select file from detections where id = ?""", [int(id)])
    rows = cur.fetchall()
    file = None
    if len(rows) > 0:
        file = rows[0][0]
        file = os.path.join(heket_config.OUT_DIR, file)
        if not os.path.isfile(file):
            file = None

    conn.close()
    if file is not None:
        buf = heket_classifier.generate_spectrogram(file , "" )
        return send_file(buf, mimetype='image/png')
    else:
        return send_from_directory("web_assets", "unavailable.png")

@app.route("/setup", methods=["GET"])
def setup_page():
    return setup()

def setup(values=None,errors=None):
    global CAPS
    global EXTERNS

    long_size = 60
    html = ""
    html += "<h1>Setup Heket</h1>"

    html += """<div class="setup-tabs">
    <button type="button" id="btn-general" class="active"
        onclick="showSetupTab('general')">General</button>

    <button type="button" id="btn-sources"
        onclick="showSetupTab('sources')">Audio Sources</button>

    <button type="button" id="btn-storage"
        onclick="showSetupTab('storage')">Storage</button>

    <button type="button" id="btn-records"
        onclick="showSetupTab('records')">Records</button>

    <button type="button" id="btn-integrations"
        onclick="showSetupTab('integrations')">TurtlePond.us</button>

    <button type="button" id="btn-maintenance"
        onclick="showSetupTab('maintenance')">Maintenance</button>
    </div>
    
    """

    html += "<div class=\"setup-pane\" id=\"tab-general\"><ul>"
    html += "<h2>Configuration Values</h2>"
    html += "<form action=\"setup_save\" method=\"POST\">"
    html += "<table>"
    html += f"<tr><td>Model Sophisication:</td><td><select name=\"MODEL_LEVEL\">"
    for h in heket_config.MODEL_TYPES:
        html += "<option"
        if heket_config.MODEL_LEVEL == h:
            html += " selected"
        html += f">{h}</option>"
    html += "</select>"
    html += "</td></tr>"

#    html += f"<tr><td>Segment Length (s):</td><td><input name=\"SEGMENT_TIME\" size=\"5\" value=\"{str(heket_config.SEGMENT_TIME)}\"></td></tr>"
    html += f"<tr><td>Slice Length (s):</td><td><input name=\"SLICE_TIME\" size=\"5\" value=\"{str(heket_config.SLICE_TIME)}\"></td></tr>"
    html += f"<tr><td>Sample Rate (hz):</td><td><input name=\"SAMPLE_RATE\" size=\"5\" value=\"{str(heket_config.SAMPLE_RATE)}\"></td></tr>"
    html += f"<tr><td>Confidence Strong:</td><td><input name=\"CONF_STRONG\" size=\"5\" value=\"{heket_config.CONF_STRONG}\"></td></tr>"
    html += f"<tr><td>Iffy Min:</td><td><input name=\"CONF_IFFY_MIN\" size=\"5\" value=\"{heket_config.CONF_IFFY_MIN}\"></td></tr>"
    html += f"<tr><td>Iffy Max:</td><td><input name=\"CONF_IFFY_MAX\" size=\"5\" value=\"{heket_config.CONF_IFFY_MAX}\"></td></tr>"
    html += f"<tr><td>Weather Provider URL:</td><td><input name=\"WEATHER_PROVIDER\" size=\"{long_size}\" value=\"{str(heket_config.WEATHER_PROVIDER)}\"></td></tr>"
    html += f"<tr><td>Weather Units:</td><td><select name=\"WEATHER_UNITS\">"
    for h in ["imperial","metric"]:
        html += "<option"
        if heket_config.WEATHER_UNITS == h:
            html += " selected"
        html += f">{h}</option>"
    html += "</select>"
    html += "</td></tr>"
    html += f"<tr><td>Notification Provider:</td><td><input name=\"NOTIFICATION_PROVIDER\" size=\"{long_size}\" value=\"{heket_config.NOTIFICATION_PROVIDER}\"></td></tr>"
    html += f"<tr><td>Bout Miniumum Detections:</td><td><input name=\"BOUT_MIN_CLIPS\" size=\"5\" value=\"{heket_config.BOUT_MIN_CLIPS}\"></td></tr>"
    html += f"<tr><td>Bout Maximum Silence (s):</td><td><input name=\"BOUT_MAX_SILENT\" size=\"5\" value=\"{heket_config.BOUT_MAX_SILENT}\"></td></tr>"
    html += f"<tr><td>Data Access Layer (Datasette):</td><td><input type=\"checkbox\" name=\"DATA_ACCESS\" value=\"on\" {'checked' if heket_config.DATA_ACCESS else ''}></td></tr>"
    html += "<tr><td colspan=\"2\"><br><i>These options require configured storage.</i></td><tr>"
    html += f"<tr><td valign=\"top\">Backups (Configuration, Labeled Corpus, etc.):</td><td><input id=\"backup_checkbox\" type=\"checkbox\" name=\"BACKUP\" value=\"on\" {'checked' if heket_config.BACKUP else ''}><br>Snapshots may contain credentials or sensitive information depending on your configuration.</td></tr>"
    html += f"<tr id=\"backup_encrypt_div\"><td valign=\"top\">Snapshot Encryption:</td><td><input id=\"backup_checkbox\" type=\"checkbox\" name=\"BACKUP_ENCRYPT\" value=\"on\" {'checked' if heket_config.BACKUP_ENCRYPT else ''}><br>Encrypted snapshots require a recovery key. Loss of the key will prevent recovery.<br>See the Maintenance tab for key management.</td></tr>"
    html += f"<tr><td>Archive (Raw PAM Recordings):</td><td><input type=\"checkbox\" name=\"ARCHIVE\" value=\"on\" {'checked' if heket_config.ARCHIVE else ''}></td></tr>"
    html += "</table><br>"
    html += """<script>
    function toggleBackupEncryptionDiv() {
        if (document.getElementById('backup_checkbox').checked) {
            document.getElementById('backup_encrypt_div').style.display = 'table-row';
        } else {
            document.getElementById('backup_encrypt_div').style.display = 'none';
        }
    }
    document.getElementById('backup_checkbox').addEventListener("change", () => {toggleBackupEncryptionDiv() });
    toggleBackupEncryptionDiv();
    </script>"""

    html += "<button type=\"submit\">Save</button>"
    html += "</form>"
    html += "</ul></div>"

    html += "<div class=\"setup-pane\" id=\"tab-sources\"><ul>"
    html += "<h2>Audio Sources</h2>"
    options = []
    divs = ""
    js = ""

    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select source_id, name from sources order by name """)
    html += "<form method=\"POST\" action=\"update_audio_source\">"
    html += '<label>Source</label><select id="audio_source_id" name="audio_source_id"><option value="0">&lt; new &gt;</option>'
    rows = cur.fetchall()
    for r in rows:
        html += f"<option value=\"{r[0]}\">{r[1]}</option>"

    html += '</select><br>'

    for key, value in heket_audio_source.types().items():
        divs += f"<div id=\"audio_source_{key}_div\">"
        options.append( {"name": value["name"], "value": key} )
        if ("check" in heket_audio_source.types()[key] and heket_audio_source.types()[key]["check"]()) or "check" not in heket_audio_source.types()[key]:
            divs += turtlepond.html.render_fields(heket_audio_source.configuration(key),values,errors,prefix=key +"_") 
        else:
            divs += heket_audio_source.types()[key]["correction"]

        js += f'document.getElementById("audio_source_{key}_div").hidden = type !== "{key}";'
        divs += "</div>"

    html += turtlepond.html.render_fields(  {           "audio_source_type": {
                "type": "select",
                "label": "Source Type",
                "required": True,
                "options": options,
                "onchange": "switchAudioSourceType();"
            }},values,errors) + divs

    html += f'<script>function switchAudioSourceType() {{ const type = document.getElementById("audio_source_type").value; {js} }} switchAudioSourceType()</script>'

    html += "<br><button type=\"submit\">Update</button><br><br>"
    html += "</form>"
    html += "</ul></div>"

    html += "<div class=\"setup-pane\" id=\"tab-records\"><ul>"
    html += "<h2>Current Record Definitions</h2>"
    cur.execute("select name, version, active, record_def_id, scope from record_definitions")
    html += "<ul>"
    for r in cur.fetchall():
        html += f"<a href=\"/setup\" onclick=\"toggleRecordDefinition({r[3]}, "
        if r[2]:
            html += "'off')\">🟢 "
        else:
            html += "'on')\">🔴 "
        html += "</a>"
        html += f"{r[0]} v{r[1]} ({r[4]})<br>"
    html += "</ul>"
    html += "<h2>Upload New Record Definition</h2>"
    html += "<form action=\"/record_definition\" method=\"post\" enctype=\"multipart/form-data\">"
    html += "<input type=\"file\" name=\"file\" accept=\".json\">"
    html += "<button type=\"submit\">Upload</button>"
    html += "</form>"
    html += """
    <h2>Add Record</h2>
    <ul>
    Record Type: <select id="heket_new_record_select" onchange="source_info_change_record(this.value)"></select>
    </ul>

    <h2>Current Records</h2>
    <ul><div id="heket_records_form"></div></ul>
    """
    html += "</ul></div>"

    html += "<div class=\"setup-pane\" id=\"tab-storage\"><ul>"
    if values is None:
        values = dict(heket_config.STORAGE_CFG[heket_config.STORAGE_BACKEND])
        values["backend"] = heket_config.STORAGE_BACKEND
        values["rclone"] = heket_config.STORAGE_RCLONE
    html += setup_storage_form(values=values, errors=errors)
    html += "</div>"

    html += "<div class=\"setup-pane\" id=\"tab-maintenance\"><ul>"
    html += "<h2>Update</h2>"
    html += "<form action=\"update\" method=\"POST\">"
    html += "<button type=\"submit\">Check for updates</button>"
    html += "</form>"

    if heket_config.BACKUP:
        html += "<br><h2>Backups</h2>"
        last_backup = heket_common.get_key('backup.last_backup')
        if last_backup is None:
            last_backup = 'Not yet performed'
        else:
            last_backup = turtlepond.dates.epoch_to_local(last_backup)
        html += f"Heket is configured to automatically back up the database and corpus once a day.<br>Last successful backup: {last_backup}.<br><br>"
        html += "<form action=\"backup\" method=\"POST\">"
        html += "<button type=\"submit\">Back up now</button>"
        html += "</form>"

    if heket_config.BACKUP_ENCRYPT_KEY is not None:
        html += "<br><h2>Backup Encryption Key</h2>"
        html += "This key is required to recover encrypted Heket snapshots. Download and retain this key in a secure location separate from your Heket installation. If both your installation and recovery key are lost, encrypted snapshots cannot be recovered. TurtlePond does not retain a copy of your key.<br><br>"
        html += "<a href=\"/download_backup_key\">Download the key</a>"

    html += "</ul></div>"

    if EXTERNS:
        html += "<div class=\"setup-pane\" id=\"tab-integrations\"><ul>"
        html += "<h2>Link to TurtlePond.us</h2>Linking lets Heket download starter audio clips and contribute recordings to the shared corpus."
        html += " It also enables integrations with services such as iNaturalist.<br>No complicated registration required.<br><br>"
        ok = False

        res = conf = None
        if heket_config.TURTLEPOND is not None:
            try:
                res, conf = heket_common.test_key()
            except Exception as e:
                res = False

        if heket_config.TURTLEPOND_KEY == None or not res:
            html += "The link has not been established or is broken."
        else:
            
            html += "The link is working correctly. Reported capabilities are " + ", ".join(conf["capabilities"]) + ". "
            CAPS = conf["capabilities"]
            ok = True
            
        html += "  <form style=\"display: inline\" method=\"POST\" action=\"turtlepond_link\" onsubmit=\"return confirm('Do you want to reconnect?')\"><button type=\"submit\">Reconnect</button></form>"

        if ok:
            html += "<br><br><form style=\"display: inline\" method=\"POST\" action=\"turtlepond_manage\" target=\"_blank\"><button type=\"submit\">Manage Integrations</button></form>"
            html += "  <form style=\"display: inline\" method=\"POST\" action=\"turtlepond_clips\"><button type=\"submit\">Download Clip Packs</button></form>"

        html += "</ul></div>"

    html += """
        <script>
    document.addEventListener('DOMContentLoaded', () => {
    const name = sessionStorage.getItem('heket-setup-tab') || 'general';

    showSetupTab(
        document.getElementById(`tab-${name}`) ? name : 'general'
    );
    });
    </script>"""


    return make_page(title = "Setup", content = html)

@app.route("/backup", methods=["POST"])
def backup():
    notify_pipeline("backup")
    return redirect(url_for("setup_page"))

@app.route("/download_backup_key")
def download_txt():
    buffer = io.BytesIO(heket_config.BACKUP_ENCRYPT_KEY.encode("utf-8"))
    
    resp = make_response(
        send_file(
        buffer,
        mimetype="text/plain",
        as_attachment=True,
        download_name="heket_backup_key.txt",
        max_age=0
    ))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp

@app.route("/record_definition", methods=["POST"])
def record_definition():
    try:
        if 'file' not in request.files:
            flash('No file part')
            return redirect(request.url)
        file = request.files['file']    
        file = json.loads(file.read())

        conn = get_db()
        cur = conn.cursor()
        print(file)
        cur.execute(f"""select record_def_id from record_definitions where name = ? and version = ?""", [file["record_definition"]["title"],file["metadata"]["version"]])
        row = cur.fetchone()
        print("Found row", row)
        if row is None:
            print("Definition is not present; import")
            cur.execute("update record_definitions set active = ? where name = ?", [0,file["record_definition"]["title"]])
            cur.execute("insert into record_definitions (name, version, definition, created_ts, active, scope, jmes_succinct) values (?,?,?,?,?,?,?)",
                        [file["record_definition"]["title"],file["metadata"]["version"],json.dumps(file["record_definition"]),turtlepond.dates.get_epoch(),
                         1,file["metadata"]["scope"],file["summary_strings"]["observation"]  ])
            print(file["summary_strings"]["observation"])
            conn.commit()
            flash("Record definition imported")
        else:
            flash("Ignoring duplicate record definition")
    except:
        flash("Error importing record definition")

    return redirect(url_for("setup_page"))
    
@app.route("/api/source/<source_id>", methods=["GET"])
def audio_source_get(source_id):
    id = int(source_id)
    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select config from sources where source_id = ?""", [id])
    rows = cur.fetchall()
    if len(rows) == 1:
        return json.loads(rows[0][0])
    else:
        return {}

@app.route("/update_audio_source", methods=["POST"])
def audio_source_update():
    id = int(request.form["audio_source_id"])
    type = request.form["audio_source_type"] 

    vals = {}
    vals["type"]= type

    type += "_"

    for v in request.form:
        if v.startswith(type):
            vals[v.replace(type,"",1)] = request.form[v]

    if "enabled" in vals and vals["enabled"] == "on":
        enabled = 1
    else:
        enabled = 0

    conn = get_db()
    cur = conn.cursor()

    if id == 0:
        cur.execute(f"""insert into sources (type, name, lat, lon, config,enabled,retention_days,updated_ts) values (?,?,?,?,?,?,?,?)""",
                     [vals["type"], vals["name"], vals["latitude"], vals["longitude"], heket_audio_source.toJson(values=vals), enabled,vals["retention"],turtlepond.dates.get_epoch()])
    else:
        cur.execute(f"""update sources set type=?,name=?,lat=?,lon=?,config=?,enabled=?,retention_days=?,updated_ts=? where source_id=?""", 
                    [vals["type"], vals["name"], vals["latitude"], vals["longitude"], heket_audio_source.toJson(values=vals), enabled, vals["retention"], turtlepond.dates.get_epoch(), id])
    conn.commit()

    update_source_names()
    load_status_sources()

    flash("Updated sources")
    signal_pipeline()
    return redirect(url_for("setup_page"))

@app.route("/update", methods=["POST","GET"])
def update():
    response = requests.get("https://api.github.com/repos/lux-k/heket/tags?per_page=10")
    res = response.json()

    match = re.search(r'v(\d+\.\d+)', res[0]["name"])    

    html = "<h1>Update Heket</h1><ul>"
    html += f"This Heket is currently at v{heket_config.VERSION:.2f}.<br>"

    new_version = 0
    if match:
        new_version = float(match.group(1))

    html += f"Advertised Heket is at v{new_version:.2f}.<br><br>"

    if new_version > heket_config.VERSION:
        result = subprocess.run(["systemctl", "list-unit-files", "heket-update.service"], capture_output=True, text=True)
        match = re.search(r'1 unit files', result.stdout)
        if match:
            html += "<form method=\"POST\" action=\"update_do\"><button type=\"submit\">Update</button></form>"
        else:
            html += "This Heket is either custom installed or running in a container. Manual update is required."
    else:
        html += "No update is necessary."
    html += "</ul>"

    return make_page(title = "Update", content=html)

@app.route("/update_do", methods=["POST","GET"])
def update_do():
    html = "<h1>Update Heket</h1><ul>"
    html += f"Heket has been instructed to update. Recheck the web interface in a few seconds.<br><br></ul>"

    try:
        result = subprocess.run(["sudo", "/usr/bin/systemctl", "start", "heket-update.service"], capture_output=True, text=True)
    except Exception as e:
        pass

    return make_page(title = "Update", content=html)

@app.route("/turtlepond_clips", methods=["POST","GET"])
def turtlepond_clips():
    global PACK_DL

    try:
        packs = get_packs(True)        
        if packs is not None:
            html = "<h1>Download TurtlePond.us Clip Packs</h1><ul>" 
            html += "Clip packs from TurtlePond.us allow Heket to learn from community clips and enables your installation to be useful, faster. As you label and customize your installation, Heket will rely less on community clips and more on your own recordings.<br><br>"
            html += "For best results, select packs for the frogs and toads you expect to hear, along with typical non-frog sounds such as birds, insects, traffic, and ambient noise.<br><br>"
            html += "Select the clips you want added to your Heket installation. After the clips load, model retraining will happen automatically.<br><br>"
            if not PACK_DL:
                html += "<form method=\"POST\" action=\"/turtlepond_clips_download\">Available Clip Packs:<br><select name=\"packs\" multiple style=\"width: 200px;\">"
                for p in packs:
                    html += f"<option value=\"{str(p['pack_id'])}\">{p['label']}</option>"
                html += "</select><br><br><button type=\"submit\">Add clip packs</button></form>"
            else:
                html += "Pack download already in progress. Please wait for it to complete."
            html += "</ul>"
            return make_page(title="Download Clip Packs", content=html)
        else:
            return make_page(title="Clip Download Failed", content="<h1>Clip Download Failed</h1>Please try again later.")
    except Exception as e:
        return make_page(title="Clip Download Failed", content="<h1>Clip Download Failed</h1>Please try again later.")

@app.route("/turtlepond_clips_download", methods=["POST"])
def turtlepond_clips_download():
    global PACK_DL

    if PACK_DL == False:
        packs = request.form.getlist("packs")
        PACK_DL = True
        threading.Thread(target=download_install_packs, daemon=True, args=[packs]).start()
        flash("Beginning clip pack download...")
    else:
        flash("Please waiting for existing pack download to finish.")

    return redirect(url_for("turtlepond_clips"))

def get_packs(override=False):
    global PACK_CACHE

    if PACK_CACHE is not None and override is False:
        return PACK_CACHE
    else:
        response = requests.get(heket_config.TURTLEPOND + f"packs?sample_rate={str(heket_config.SAMPLE_RATE)}&duration={str(heket_config.SLICE_TIME)}", headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})
        res = response.json()
        PACK_CACHE = res
        return PACK_CACHE

def download_install_packs(packs):
    global PACK_DL
    global CUSTOM_MODELS

    if len(packs) == 0:
        PACKS_DL = False
        return
    try:
        time.sleep(3)
        all_packs = get_packs()
        #sl = f"{heket_config.SLICE_TIME}s"
        #sl = sl.replace(".","_")
        for pack in packs:
            response = requests.get(heket_config.TURTLEPOND + f"packs/{str(pack)}", headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})
            response.raise_for_status()
            response = response.json()
            pack_info = next((item for item in all_packs if item.get("pack_id") == int(pack)), None)

            if pack_info is None:
                raise ValueError("Unknown pack found")

            with requests.get(response["url"], stream=True) as r:
                r.raise_for_status()

                # make sure to import the label to both the contrib area
                # and to the normal label area
                destination = heket_common.specs_to_directory(label=os.path.join("..","contrib",pack_info["label"]),duration=heket_config.SLICE_TIME)
                os.makedirs(destination, exist_ok=True)

                with tarfile.open(fileobj=r.raw, mode="r|*") as tar:
                    for member in tar:
                        if bool(re.match(r"^[0-9a-fA-F_\-]+\.wav$", member.name)):
                            tar.extract(member, path=destination)

            simple_notify(pack_info["label"] + " clip pack installed")
            os.makedirs(heket_common.specs_to_directory(label=pack_info["label"],duration=heket_config.SLICE_TIME), exist_ok=True)
        simple_notify("All clip packs downloaded and installed")
        simple_notify("Initiating model creation")
        model_trainer_watcher()
        model_switch(CUSTOM_MODELS[0])
        update_labels()
        simple_notify("Switching to newly built model " + CUSTOM_MODELS[0])

    except Exception as e:
        print("Pack install error:", e)
        simple_notify("Error loading pack")
    finally:
        PACK_DL = False

@app.route("/turtlepond_link", methods=["POST"])
def turtlepond_link():
    key = heket_common.key_generate()

    try:
        response = requests.post(heket_config.TURTLEPOND + "device/register", json={"device_key": key})

        if response.status_code == 200:
            heket_config.save_config_value("HEKET_TURTLEPOND_KEY",key)
            heket_config.TURTLEPOND_KEY = key
            res = response.json()
            html = f"<h1>Complete Linking</h1><ul>To complete the link, enter this code: <b>{res['challenge']}</b> on the <a href=\"{res['challenge_url']}\" target=\"_blank\">TurtlePond</a> website (new tab) within a few minutes." 
            html += f"<br><br>After completing that step, <a href=\"{url_for('setup')}\">recheck the setup</a>."
            return make_page(title="Complete Linking", content=html)
        else:
            return make_page(title="Link Failed", content="<h1>Linking Failed</h1>Please try again later.")
    except Exception as e:
        return make_page(title="Link Failed", content="<h1>Linking Failed</h1>Please try again later.")
        
@app.route("/turtlepond_manage", methods=["POST"])
def turtlepond_manage():
    try:
        response = requests.post(heket_config.TURTLEPOND + "session", headers={'X-Heket-ID': heket_config.TURTLEPOND_KEY})
        if response.status_code == 200:
            res = response.json()
            return redirect(res["url"])
        else:
            return make_page(title="Management Failed", content="<h1>Management Failed</h1>Please try again later.")
    except Exception as e:
        return make_page(title="Management Failed", content="<h1>Management Failed</h1>Please try again later.")

def checkbox_to_bool(name):
    if name in request.form and request.form[name] == "on":
        return True
    else:
        return False

@app.route("/setup_save", methods=["POST"])
def setup_save():
    conf_strong = request.form["CONF_STRONG"]
    iffy_min = request.form["CONF_IFFY_MIN"]
    iffy_max = request.form["CONF_IFFY_MAX"]
    model_level = request.form["MODEL_LEVEL"]
    sample_rate = request.form["SAMPLE_RATE"]
#    segment_len = request.form["SEGMENT_TIME"]
    slice_len = request.form["SLICE_TIME"]
    weather_prov = request.form["WEATHER_PROVIDER"]
    weather_units = request.form["WEATHER_UNITS"]
    notif_prov = request.form["NOTIFICATION_PROVIDER"]
    bout_clips = request.form["BOUT_MIN_CLIPS"]
    bout_silence = request.form["BOUT_MAX_SILENT"]

    
    archive = checkbox_to_bool('ARCHIVE')
    backup =  checkbox_to_bool('BACKUP')
    backup_encrypt =  checkbox_to_bool('BACKUP_ENCRYPT')
    data_access =  checkbox_to_bool('DATA_ACCESS')

    heket_config.save_config_value("HEKET_CONF_STRONG",conf_strong)
    heket_config.save_config_value("HEKET_CONF_IFFY_MIN",iffy_min)
    heket_config.save_config_value("HEKET_CONF_IFFY_MAX",iffy_max)
    heket_config.save_config_value("HEKET_MODEL_LEVEL",model_level)
    heket_config.save_config_value("HEKET_SAMPLE_RATE",sample_rate)
#    heket_config.save_config_value("HEKET_SEGMENT_TIME",segment_len)
    heket_config.save_config_value("HEKET_SLICE_TIME",slice_len)
    heket_config.save_config_value("HEKET_WEATHER_PROVIDER",weather_prov)
    heket_config.save_config_value("HEKET_WEATHER_UNITS",weather_units)
    heket_config.save_config_value("HEKET_NOTIFICATION_PROVIDER", notif_prov)
    heket_config.save_config_value("HEKET_BOUT_MIN_CLIPS", bout_clips)
    heket_config.save_config_value("HEKET_BOUT_MAX_SILENT", bout_silence)
    heket_config.save_config_value("HEKET_ARCHIVE", str(archive))
    heket_config.save_config_value("HEKET_BACKUP", str(backup))
    heket_config.save_config_value("HEKET_BACKUP_ENCRYPT", str(backup_encrypt))
    heket_config.save_config_value("HEKET_DATA_ACCESS", str(data_access))
    
    signal_pipeline()
    heket_config.reload()

    flash("Configuration saved")
    return redirect(url_for("index"))
    
@app.route("/model_train", methods=["POST"])
def model_train():
    global TRAINING
    if TRAINING is None:
        threading.Thread(target=model_trainer_watcher, daemon=True).start()
        flash("Model training initiated")
    else:
        flash("Already training a model")
        
    return redirect(url_for("index"))

def model_trainer_watcher():
    global TRAINING
 
    TRAINING = subprocess.Popen([sys.executable, "heket_train.py"]) 
    if TRAINING is not None:
        TRAINING.wait()
        simple_notify("Model training complete")
        TRAINING = None
        update_models()

def signal_pipeline():
    try:
        file = os.path.join(heket_config.DATA_DIR, "heket.pid")
        if Path(file).exists:
            with open(file) as f:
                pid = int(f.read())

            os.kill(pid, 0)  # check if process exists
            os.kill(pid, signal.SIGUSR1)

    except ProcessLookupError:
        print("Heket process not running")    

def notify_pipeline(command, opts=None):
    try:
        response = requests.post('http://localhost:4999/' + command, json=opts)
    except Exception as e:
        print(f"Error sending notification to pipeline: {e}")

@app.route("/bout_create", methods=["POST"])
def bout_create():
    bout_start = request.form["bout_start"]
    bout_end = request.form["bout_end"]
    species = request.form["label"]
    
    bout_start_id = None
    bout_end_id = None
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""select min(id) from detections where recorded_ts > ? and recorded_ts < ?""", window_datetime(bout_start))
    rows = cur.fetchall()
    if len(rows) > 0 and rows[0][0] is not None:
        bout_start_id = rows[0][0]
    else:
        flash("Bout start time not found")
        
    cur.execute(f"""select max(id) from detections where recorded_ts > ? and recorded_ts < ?""", window_datetime(bout_end))
    rows = cur.fetchall()
    if len(rows) > 0 and rows[0][0] is not None:
        bout_end_id = rows[0][0]
    else:
        flash("Bout end time not found")

    if bout_start_id is not None and bout_end_id is not None and bout_start_id > bout_end_id:
        temp = bout_start_id
        bout_start_id = bout_end_id
        bout_end_id = temp
        
    cur.execute(f"""select min(d.recorded_ts), max(d.recorded_ts), min(ds.confidence), max(ds.confidence), avg(ds.confidence), count(distinct d.id) 
        from detections d join detection_slices ds on d.id = ds.detection_id where id >= ? and id <= ? and ds.bout_id is null and coalesce(ds.labeled, ds.prediction) = ?""", [bout_start_id, bout_end_id, species])
    rows = cur.fetchall()
    if len(rows) > 0:
        cur.execute(f"""insert into bouts (label, start_detection_id, end_detection_id, start_ts, end_ts, conf_min, conf_max, conf_avg, clips) values (?,?,?,?,?,?,?,?,?)""",[species, bout_start_id, bout_end_id] + list(rows[0]))
        bout_id = cur.lastrowid
        cur.execute(f"""update detection_slices set bout_id = ? where  detection_id >= ? and detection_id <= ? and bout_id is null and coalesce(labeled, prediction) = ?""",[bout_id, bout_start_id, bout_end_id, species])
        conn.commit()
        flash("Bout created")
    else:
        flash("No clips found for bout")

    return redirect(url_for("index"))

@app.route("/bout_delete", methods=["GET"])
def bout_delete():
    bout_id = int(request.args["id"])

    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""update detection_slices set bout_id = null where bout_id = ?""", [bout_id])
    cur.execute(f"""delete from bouts where bout_id = ?""", [bout_id])
    conn.commit()
    flash("Bout deleted")

    return redirect(url_for("index"))

@app.route("/bout_note", methods=["POST"])
def bout_note():
    bout_id = int(request.form["bout_id"])
    note = request.form["note"]

    conn = get_db()
    cur = conn.cursor()
    cur.execute(f"""update bouts set notes =? where bout_id = ?""", [note, bout_id])
    conn.commit()

    flash("Bout note saved")

    return redirect(url_for("bout_review",bout_id=bout_id))

@app.route("/bout_review", methods=["GET"])
def bout_review():
    bout_id = int(request.args["bout_id"])

    # this is ugly and largely ripped out of the class review
    # it should probably not be
    
    page = None
    labeled = None
    
    sess_key = "bout " + str(bout_id)
    if sess_key not in session or not isinstance(session[sess_key], dict):
        session[sess_key] = {}
        
    if "page" in request.args:
        page = int(request.args["page"])
    elif sess_key in session and "page" in session[sess_key]:
        page = int(session[sess_key]["page"])
    else:
        page = 1
    
    if "labeled" in request.args:
        labeled = request.args["labeled"]
    elif sess_key in session and "labeled" in session[sess_key]:
        labeled = session[sess_key]["labeled"]
    else:
        labeled = "B"

    session[sess_key]["page"] = page
    session[sess_key]["labeled"] = labeled

    html = f"<h1>Review Bout</h1><ul>"

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""select notes from bouts where bout_id = ?""",[bout_id])
    rows = cur.fetchall()
    html += f"<form method=\"POST\" action=\"bout_note\"><input type=\"hidden\" name=\"bout_id\" value=\"{bout_id}\">"
    html += "Notes:<br><textarea name=\"note\" rows=\"5\" cols=\"50\">"
    if rows[0][0] is not None:
        html += rows[0][0]
    html += "</textarea> <button type=\"submit\">Save</button>"
    html += "</form>"

    sql_pages = f"""SELECT count(*) FROM detections d WHERE  EXISTS (SELECT 1  FROM detection_slices ds  WHERE ds.detection_id = d.id and """
    sql_query = f"""SELECT d.id, d.recorded_ts, d.file, d.curated, w.temp_c, w.humidity, w.pressure_mb, w.rain_rate_mm, s.source_id
         FROM detections d LEFT JOIN weather w ON d.weather_id = w.weather_id
        join sources s
        on d.source_id = s.source_id
        WHERE EXISTS (SELECT 1
        FROM detection_slices ds  WHERE ds.detection_id = d.id and """
    
    sql_args = []

    if labeled == "Y":
        sql_query += "ds.labeled is not null "
        sql_pages += "ds.labeled is not null "
    elif labeled == "N":
        sql_query += "ds.labeled is null "
        sql_pages += "ds.labeled is null "
    else:
        sql_query += "1=1 "
        sql_pages += "1=1 "

        pass

    sql_query += "and ds.bout_id = ?"
    sql_pages += "and ds.bout_id = ?"

    sql_query += ")"
    sql_pages += ")"

    sql_args += [bout_id]

    limit = 25
    cur.execute(sql_pages, sql_args)
    max_page = math.ceil( cur.fetchall()[0][0] / limit )

    sql_query += """ORDER BY id DESC LIMIT ? offset ?"""
    sql_args += [limit, (page - 1) * limit]
    cur.execute(sql_query, sql_args)
        
    rows = cur.fetchall()
    
    filter_html = "<fieldset style=\"width: 150px;\"><legend>  Filters  </legend>"
    filter_html += f"<form style=\"display: inline\" method=\"GET\"><input type=\"hidden\" name=\"bout_id\" value=\"{bout_id}\">Labeled: <select onchange=\"this.form.submit()\" name=\"labeled\">"
    
    for opt in ["Yes","No","Both"]:
        filter_html += f"<option value=\"{opt[0]}\""
        if labeled == opt[0]:
            filter_html += " selected"
        filter_html += f">{opt}</option>"
    filter_html += "</select></form>" 
    filter_html += "</fieldset><br>"
    filter_html += "<li style=\"list-style-type: none;\">" 
    filter_html += paginate("bout_review", "page", page, max_page) + "<br><br>"
    filter_html += "</li>"

    html += filter_html
    for r in rows:
        html += f"<li>"
        weather = {"temp_c": r[4], "humidity": r[5], "pressure_mb": r[6], "rain_rate_mm": r[7], "date_ts": r[1]}
        html += make_detection(id = r[0], recorded = turtlepond.dates.epoch_to_local(r[1]), file = r[2], curated = r[6], weather=weather, route=request.full_path,
                                slices=detection_get_slices(r[0]), source_id=r[8],
                               slice_filter=lambda d: d["bout_id"] == bout_id)
        html += "</li><br>"

    html += "<li style=\"list-style-type: none;\">" + paginate("bout_review", "page", page, max_page) + "</li>"
    html += "</ul>"

    return make_page(title = "Review Bout", content = html)

def detection_get_slices(detection_id):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""select ds.slice_id, ds.prediction, ds.confidence, ds.labeled, cmd.target, ds.curated, ds.bout_id from detection_slices ds left join class_metadata cmd
        ON cmd.label_name = COALESCE(ds.labeled, ds.prediction)
        where detection_id = ?
    """, [detection_id])
    slices = []
    for s in cur.fetchall():
        slices.append({"slice_id": s[0], "prediction": s[1], "confidence": s[2], "labeled": s[3], "target": s[4], "curation": s[5], "bout_id": s[6]})

    return slices

@app.route('/last_heard')
def last_heard():
    global LAST_HEARD
    if LAST_HEARD is not None:
        return LAST_HEARD
    return ""

# obsolete
def classifier_watcher():
    print("Classifier watcher thread running")
    global SSE_COND
    global SSE_MSG
    global LAST_HEARD
    
    last_mod = 0

    while True:
        if Path(heket_config.CURRENT_STATE).is_file():
            break
        time.sleep(5)

    while True:
        curr_mod = os.path.getmtime(heket_config.CURRENT_STATE)
        if last_mod != curr_mod:
            with open(heket_config.CURRENT_STATE) as f:
                data = json.load(f)
                if "label" in data:
                    data["label"] = label_to_name(data["label"])
                if "confidence" in data:
                    data["confidence"] = f"{data['confidence']:.2f}"

                data["last_update"] = int(time.time())

            with SSE_COND:
                LAST_HEARD = json.dumps(data)
                SSE_MSG = f"event: soundscape\ndata: {LAST_HEARD}\n\n"
                publish(SSE_MSG)
                SSE_COND.notify_all()

            last_mod = curr_mod
        time.sleep(3)

@app.route('/api/enrichment/wikipedia/<label_name>')
def species_cache_wikipedia(label_name):
    conn = get_db()
    cur = conn.cursor()

    src = 'wikipedia'
    cur.execute("""select last_update_ts, data from class_enrichment where source =? and label_name = ?""", [src, label_name])
    row = cur.fetchone()
    if row is None or (row[0] + 86400 * 7) < turtlepond.dates.get_epoch():
        #cache expired for this entry
        print("Cache expired")

        cache = {"title": label_name, "extract": "Information not found on Wikipedia.", "url": None}
        try:
            cur.execute("""select latin_name from class_metadata where label_name = ?""", [label_name])
            row = cur.fetchone()
            if row is not None:
                wiki = requests.Session()

                wiki.headers.update({
                    "User-Agent": "Heket/" + str(heket_config.VERSION) + " (https://github.com/lux-k/heket)"
                })

                response = wiki.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "titles": row[0],
                        "redirects": 1,
                        "prop": "extracts|pageimages|info|pageprops",
                        "ppprop": "wikibase_item",
                        "exintro": 1,
                        "explaintext": 1,
                        "pithumbsize": 400,
                        "inprop": "url",
                        "format": "json",
                        "formatversion": 2
                    },
                    timeout=10
                    )

                response.raise_for_status()
                data = response.json()

                if "query" in data and "pages" in data["query"] and len(data["query"]["pages"]) > 0:
                    cache = {"title": data["query"]["pages"][0]["title"], "extract": data["query"]["pages"][0]["extract"], "url": data["query"]["pages"][0]["fullurl"]}
                    orig_data = data
                    if "thumbnail" in data["query"]["pages"][0]:
                        img = data["query"]["pages"][0]["pageimage"]
                        thumbnail = data["query"]["pages"][0]["thumbnail"]["source"]

                        response = wiki.get(
                            "https://en.wikipedia.org/w/api.php",
                            params = {
                                "action": "query",
                                "titles": f"File:{img}",
                                "prop": "imageinfo",
                                "iiprop": "extmetadata",
                                "format": "json",
                                "formatversion": 2
                            },
                            timeout=10
                            )

                        response.raise_for_status()

                        data = response.json()
                        cache["img_license"] = data["query"]["pages"][0]["imageinfo"][0]['extmetadata']["Credit"]["value"] + f", <a href=\"{data['query']['pages'][0]['imageinfo'][0]['extmetadata']['LicenseUrl']['value']}\">{data['query']['pages'][0]['imageinfo'][0]['extmetadata']['LicenseShortName']['value']}</a>."

                        path = os.path.join(heket_config.DATA_DIR, "cache","enrichment",src)
                        #print("Path=",path)
                        os.makedirs(path, exist_ok=True)
                        file_name = label_name + Path(img).suffix

                        #print(thumbnail)
                        response = wiki.get(thumbnail)
                        response.raise_for_status()

                        with open(os.path.join(path, file_name), "wb") as file:
                            file.write(response.content)
                        cache["img_file"] = file_name

                    data = orig_data
                    if "pageprops" in  data["query"]["pages"][0] and "wikibase_item" in data["query"]["pages"][0]["pageprops"]:
                        cache["wikibase_id"] = data["query"]["pages"][0]["pageprops"]["wikibase_item"]
                        response = wiki.get(
                            "https://www.wikidata.org/w/api.php",
                            params={
                                "action": "wbgetentities",
                                "ids": cache["wikibase_id"],
                                "props": "claims",
                                "format": "json"
                            },
                            timeout=10
                        )

                        response.raise_for_status()
                        data = response.json()

                        if "P141" in data["entities"][cache["wikibase_id"]]["claims"]:
                            #we found it
                            pass
                        elif "P12765" in data["entities"][cache["wikibase_id"]]["claims"]:
                            #see if we're referred
                            cache["wikibase_id"] = data["entities"][cache["wikibase_id"]]["claims"]["P12765"][0]["mainsnak"]["datavalue"]["value"]["id"]
                            response = wiki.get(
                                "https://www.wikidata.org/w/api.php",
                                params={
                                    "action": "wbgetentities",
                                    "ids": cache["wikibase_id"],
                                    "props": "claims",
                                    "format": "json"
                                },
                                timeout=10
                            )

                            response.raise_for_status()
                            data = response.json()

                        IUCN_STATUS = {
                            "Q211005":   ("LC", "Least Concern"),
                            "Q719675":   ("NT", "Near Threatened"),
                            "Q278113":   ("VU", "Vulnerable"),
                            "Q96377276": ("EN", "Endangered"),
                            "Q219127":   ("CR", "Critically Endangered"),
                            "Q239509":   ("EW", "Extinct in the Wild"),
                            "Q237350":   ("EX", "Extinct"),
                            "Q3245245":  ("DD", "Data Deficient"),
                            "Q3350324":  ("NE", "Not Evaluated"),
                        }

                        cache["iucn_redlist_abbr"], cache["iucn_redlist_label"] = IUCN_STATUS[ data["entities"][cache["wikibase_id"]]["claims"]["P141"][0]["mainsnak"]["datavalue"]["value"]["id"] ]
        except Exception as e:
            print(e)

        print(cache)
        cur.execute("""insert into class_enrichment (source, label_name, last_update_ts, data) values (?,?,?,?) on conflict(source, label_name) do update set last_update_ts = excluded.last_update_ts, data = excluded.data""", ['wikipedia', label_name, turtlepond.dates.get_epoch(), json.dumps(cache)])
        conn.commit()
        return cache
    else:
        return json.loads(row[1])

def classifier_demo_page(prediction=""):
    html = "<h1>Classifier Demo</h1><ul>Picture this being an app on a phone. The user either records live audio or finds a recorded clip on their phone.<br>I provided some frog clips below for convenience.</ul>"
    html += "<h2>Sample Audio</h2>"
    html += "<ul>Listen to each sound to verify the content. Then, download them.<br><br>"
    html += "<li>American Bullfrog<br><audio controls style=\"height:10px;\" src=\"/heket/sounds/Bullfrog_Sample.wav\"></audio><br><br>"
    html += "<li>Fowler's Toad<br><audio controls style=\"height:10px;\" src=\"/heket/sounds/Fowlers_Sample.wav\"></audio><br><br>"
    html += "<li>Mystery Sound<br><audio controls style=\"height:10px;\" src=\"/heket/sounds/Mystery_Sample.wav\"></audio><br><br>"
    html += "</ul>"
    if prediction != "":
        html += f"<h2>Prediction Result</h2><ul>{prediction}</ul>"
    html += "<h2>Classify Audio</h2>"
    html += "<ul>Upload a sample clip or find your own. Click 'Identify' to ask Heket for a prediction.<br><br>"
    html += "<form method=\"POST\" enctype=\"multipart/form-data\"><input type=\"file\" name=\"file\">"
    html += "<button type=\"submit\">Identify</button></form>"
    html += "</ul>"
    
    return make_classifier_page(title="Test Heket", content=html)

@app.route('/heket/classifier_demo/', methods=['GET', 'POST'])
def classifier_demo(prediction=""):
    if request.method == 'POST':
        return classifier_demo_classify()
    else:
        return classifier_demo_page()

def classifier_demo_classify():
    file = request.files["file"]
    start = 0
    
    res = prepare_audio_file(file, start)
    if "trimmed_file" in res and res["trimmed_file"] is not None:
        pred_result = None
        try:
            out = subprocess.check_output(sys.executable + ' heket_predict.py ' + res["trimmed_file"], shell=True).decode('utf-8').splitlines()[-1]
            pred_result = json.loads(out)
        except Exception as e:
            print(f"Error running predictor: {e}")

        heket_common.delete_file(res["trimmed_file"])
        
        if pred_result is not None:
            pred_result["confidence"] = int(100 * float(pred_result["confidence"]))
            return classifier_demo_page(prediction="Prediction is " + pred_result["prediction"] + " with a confidence of " + str(pred_result["confidence"]) + "%." )
        else:
            return classifier_demo_page(prediction="Prediction error")
    else:
        return classifier_demo_page(prediction="Prediction error")

def make_classifier_page(title = "Home", content = ""):
    html = f"<html><head><title>Heket v{heket_config.VERSION}: {title}</title>"
    html += """
<link rel="stylesheet" href="/web_assets/style.css">
<link rel="apple-touch-icon" sizes="180x180" href="/web_assets/icons/apple-touch-icon.png">
<link rel="icon" type="image/png" sizes="32x32" href="/web_assets/icons/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/web_assets/icons/favicon-16x16.png">
<link rel="manifest" href="/web_assets/icons/site.webmanifest">
</head><body>
"""    
    html +="<div style=\"width: 100%; margin-bottom: 20px; text-align: center;\">"
    html += f"<img src=\"/web_assets/heket_logo_small.png\"></div><br>"
    html += f"<div style=\"width: fit-content; margin: 0 auto;\">{content}</div>"
    html += "<br><center><div style=\"width: 100%; margin-bottom: 20px;\">"
    html += f"Heket v{heket_config.VERSION} by <a href=\"mailto:kevin@turtlepond.us\">Kevin Lux</a>; Github <a href=\"https://github.com/lux-k/heket\"><img height=\"15\" width=\"15\" src=\"/web_assets/github.svg\"></a>; <a href=\"https://turtlepond.us\">TurtlePond.us</a><br>"
    html += "</div></center>"
    html += """
"""
    html += "</body></html>"
    return html

@app.route('/classifier_message', methods=['POST'])
def classifier_message():
    global SSE_MSG
    global LAST_HEARD
    
    if not request.is_json:
        return json.dumps({"error": "Request must be JSON"}), 400
        
    req = request.get_json()
    
    print("Got", req)
    
    if "topic" not in req:
        return json.dumps({"error": "Missing required field: topic"}), 400

    if req["topic"] == "soundscape":
        data = req["data"]
        if "label" in data:
            data["label"] = label_to_name(data["label"])
        if "confidence" in data:
            data["confidence"] = f"{data['confidence']:.2f}"

        data["last_update"] = int(time.time())

        LAST_HEARD = json.dumps(data)
        SSE_MSG = f"event: soundscape\ndata: {LAST_HEARD}\n\n"
        publish(SSE_MSG)
    elif req["topic"] == "notification":
        simple_notify(req["data"]["message"])
    elif req["topic"] == "update_source_names":
        update_source_names()
    elif req["topic"] == "source_state":
        print("Got source state")
        data = req["data"]
        global STATUS_SOURCES
        if data['source_id'] in STATUS_SOURCES:
            STATUS_SOURCES[data['source_id']]["status"] = data['status']
        publish(f"event: source_state\ndata: {json.dumps({'source_id': data['source_id'], 'status': data['status']})}\n\n")

    return json.dumps({"result": "ok"}), 200

def simple_notify(message):
    msg = json.dumps({"message": message})
    publish( f"event: notification\ndata: {msg}\n\n")
    
@app.route('/event_stream')
def sse_last_heard():
    def generate():
        global SSE_CLIENT_COUNT
        global SSE_CLIENT_LOCK
        global SSE_MSG

        with SSE_CLIENT_LOCK:
            SSE_CLIENT_COUNT += 1
            print(
                f"SSE CONNECT: clients={SSE_CLIENT_COUNT}, "
                f"threads={threading.active_count()}"
            )

        my_q = subscribe()

        try:
            if SSE_MSG is not None:
                msg = SSE_MSG
                yield msg

            while True:
                event = my_q.get()
                yield event

        finally:
            unsubscribe(my_q)
            with SSE_CLIENT_LOCK:
                SSE_CLIENT_COUNT -= 1
                print(
                    f"SSE DISCONNECT: clients={SSE_CLIENT_COUNT}, "
                    f"threads={threading.active_count()}"
                )
    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={"Cache-Control": "no-cache",  "X-Accel-Buffering": "no"}
    )
    
def subscribe():
    global SUBSCRIBERS_LOCK
    global SUBSCRIBERS

    q = queue.Queue()

    with SUBSCRIBERS_LOCK:
        SUBSCRIBERS.add(q)

    return q

def unsubscribe(q):
    global SUBSCRIBERS_LOCK
    global SUBSCRIBERS

    with SUBSCRIBERS_LOCK:
        SUBSCRIBERS.discard(q)

def publish(event):
    global SUBSCRIBERS_LOCK
    global SUBSCRIBERS
    
    with SUBSCRIBERS_LOCK:
        targets = list(SUBSCRIBERS)

    for q in targets:
        q.put(event)

def start_background_services():
    if False:
        threading.Thread(target=classifier_watcher, daemon=True).start()

#obsolete
@app.route("/obs_label_apply", methods=["POST"])
def obs_label():
    rec = request.form["rec"]
    label = request.form["label"]
    route = None
    if "route" in request.form:
        route = request.form["route"]

    if len(label) == 0:
        return redirect(url_for("index"))

    print(f"Labeling {rec} as {label}")

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""select labeled, file from detections where id = ?""", [int(rec)])
    rows = cur.fetchall()
    #this sample was previous labeled... delete the old recording
    #so the labels stay clean
    file = rows[0][1]
    
    if rows[0][0] is not None:
        del_file = os.path.join(heket_config.LABELED_DIR, rows[0][0], file)
        print("Deleted previously labeled file:", del_file)
        heket_common.delete_file( del_file )

    src = Path(os.path.join(heket_config.OUT_DIR, file))
    dst = Path(os.path.join(heket_config.LABELED_DIR, label, file))
    print(f"Copy {src} to {dst}")

    if not dst.exists():
        shutil.copy(src, dst)
        
    # Get existing columns
    cur.execute("""update detections set labeled = ?, curated = ?  where id = ?""", [label, 1, int(rec)])
    conn.commit()
    conn.close()

    flash("Recording labeled")
    if route is None:
        return redirect(url_for("index"))
    else:
        return redirect(route)

def setup_storage_form(values={}, errors={}):
    html = ""
    html += "<h2>Storage Setup</h2>"
    html += "<div class=\"config-form\">"
    html += f"<form action=\"{ url_for('storage_save') }\" method=\"POST\">"
    
    options = []
    divs = ""
    for key, value in turtlepond.storage.types().items():
        options.append( {"name": value["name"], "value": key} )
        divs += f"<div id=\"storage_{key}_div\">" + turtlepond.html.render_fields(turtlepond.storage.configuration(key),values,errors) + "</div>"

    html += turtlepond.html.render_fields(  {           "backend": {
                "type": "select",
                "label": "Backend",
                "required": True,
                "options": options,
                "onchange": "switchStorageBackend();"
            }}, values, errors) + divs

    html += turtlepond.html.render_fields(  {           "rclone": {
                "type": "text",
                "label": "Rclone Options",
                "required": False,
            }}, values, errors)
    
    html += f'<script>function switchStorageBackend() {{ const type = document.getElementById("backend").value; document.getElementById("storage_fs_div").hidden = type !== "fs";  document.getElementById("storage_s3_div").hidden = type !== "s3"; document.getElementById("storage_azureblob_div").hidden = type !== "azureblob" }} switchStorageBackend()</script>'
    html += "<br><button type=\"submit\">Update</button>"
    html += "</form></div>"
    return html

@app.route("/storage_save", methods=["POST"])
def storage_save():
    input_vals = request.form.to_dict()
    
    if request.form["backend"] == heket_config.STORAGE_BACKEND:
        for name, field in turtlepond.storage.configuration(request.form["backend"]).items():
            if (
                field["type"] == "password"
                and not input_vals.get(name)
                and name in heket_config.STORAGE_CFG[ request.form["backend"] ]
            ):
                input_vals[name] = heket_config.STORAGE_CFG[ request.form["backend"] ][name]
                
    values, errors = turtlepond.html.validate_fields(fields=turtlepond.storage.configuration(request.form["backend"]), values=input_vals)
    
    if errors:
        values["backend"] = input_vals["backend"]
        return setup(values,errors)
    else:
        conf = {request.form["backend"]: values}
        flash("Storage configuration saved")
        heket_config.save_config_value('HEKET_STORAGE_CFG', json.dumps(conf))
        heket_config.save_config_value('HEKET_STORAGE_RCLONE', input_vals["rclone"])
        heket_config.reload()
        return redirect(url_for("setup_page"))

if __name__ == "__main__":
    start_background_services()
    app.run(host="0.0.0.0", port=5000, threaded=True)