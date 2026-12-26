# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import heket_common
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pathlib import Path
import os
import json
import heket_config
import requests
import turtlepond.dates
import pyzipper
import shutil

def get_db():
    return heket_common.get_db()

def site_to_id(site):
    conn = get_db()
    cur = conn.cursor()

    if site.isnumeric():
        site = int(site)

    if isinstance(site,str):
        cur.execute("select site_id from sites where name = ?", [site])
    else:
        cur.execute("select site_id from sites where site_id = ?", [site])

    row = cur.fetchone()
    if not row:
        return None
    else:
        return row[0]

def publish_site(site_id):
    print("Publishing site", site_id)
    ctx = {}
    #step 1: the site context
    conn = get_db()
    cur = conn.cursor()
    cur.execute("select name, site_id from sites where site_id = ?", [site_id])
    row = cur.fetchone()

    ctx = {}

    default_publication = Path("contrib/publication")
    override_publication = Path( os.path.join(heket_config.OVERRIDE_DIR, "publication", row[0]))
    site_fs_name = row[0].lower().replace(" ","_")
    output_publication = Path(os.path.join(heket_config.CACHE_DIR, "publication", site_fs_name))

    try:
        shutil.copytree(default_publication, output_publication, dirs_exist_ok=True)
        os.makedirs(os.path.join(output_publication, "assets", "images"), exist_ok=True)
        os.makedirs(os.path.join(output_publication, "assets", "audio"), exist_ok=True)

        override_ctx = {}
        if override_publication.is_dir():
            override_json = os.path.join(str(override_publication), "override.json")
            if Path(override_json).is_file():
                with open(override_json, "r", encoding="utf-8") as file:
                    override_ctx = json.load(file)

            override_publication_site = Path(os.path.join(str(override_publication), "site"))
            if override_publication_site.is_dir():
                shutil.copytree(override_publication_site, output_publication, dirs_exist_ok=True)

        env = Environment(
            loader=FileSystemLoader(output_publication),
            autoescape=select_autoescape(["html", "xml"])
        )

        site = {
            "name": row[0], "site_id": row[1], "title": "Meet the frogs of " + row[0],
            "greeting": "Welcome to our pond...",
            "water_picture": "assets/images/pond.png",
            "welcome_blurb": "While you were sleeping, the pond was anything but quiet... tap our pond to hear our residents!",
        }

        ctx["site"] = site

        cur.execute("select label_name, latin_name, common_name from class_metadata")
        species = {}
        for r in cur.fetchall():
            frog = {"name": r[2], "latin_name": r[1]}
            resp = requests.get("http://localhost:5000/api/enrichment/wikipedia/"+r[0])
            resp = resp.json()
            img = requests.get("http://localhost:5000/enrichment/wikipedia/"+resp["img_file"])

            filename = Path(os.path.join(output_publication,"assets","images",resp["img_file"]) )
            with open(filename, "wb") as file:
                file.write(img.content)

            frog["image"] = str(filename.relative_to(output_publication))
            frog["img_attrib"] = resp["img_license"]
            frog["description"] = resp["extract"]
            frog["description_attrib"] = "Text courtesy of Wikipedia."

            cur.execute("select d.recorded_ts, d.file, d.id from detections d inner join detection_slices s on s.detection_id = d.id where (s.labeled = ?) or (s.prediction = ? and s.curated = ?) order by d.recorded_ts desc limit 1", [r[0],r[0],1])
            row = cur.fetchone()
            if row is not None:
                audio = requests.get("http://localhost:5000/recordings/"+row[1])
                
                filename = Path(os.path.join(output_publication,"assets","audio",row[1]) )
                with open(filename, "wb") as file:
                    file.write(audio.content)
                frog["audio"] = str(filename.relative_to(output_publication))

                spectro = requests.get("http://localhost:5000/spectrogram/"+str(row[2]))
                
                filename = Path(os.path.join(output_publication,"assets","images",r[0]+"_spectrogram.png") )
                with open(filename, "wb") as file:
                    file.write(spectro.content)
                frog["spectrogram"] = str(filename.relative_to(output_publication))

                frog["last_heard"] = turtlepond.dates.epoch_to_local(row[0])
    
                species[r[0]] = frog

        ctx["species"] = species

        ctx = deep_merge(ctx, override_ctx)
        print(ctx)

        with open(os.path.join(output_publication,"assets","frogs.js"), "w", encoding="utf-8") as file:
            file.write("const species = " + json.dumps(ctx["species"], indent=2) + ";")

    #    print(ctx)
    #    print(override_ctx)

        for f in list(output_publication.rglob("*.html")):
            template = env.get_template(str(f.relative_to(output_publication)))
            html = template.render(**ctx)

            with open(f, "w", encoding="utf-8") as out_file:
                out_file.write(html)    

        out_zip = Path(os.path.join(heket_config.CACHE_DIR,"publication", site_fs_name + ".zip"))

        folder_path = os.path.normpath(output_publication)
        # Get the parent directory so the root folder itself is included in the zip
        parent_dir = os.path.dirname(folder_path)

        with pyzipper.ZipFile(
            out_zip,
            'w',
            compression=pyzipper.ZIP_LZMA        
        ) as zf:
            # Password must be encoded as bytes

            for root, dirs, files in os.walk(folder_path):
                # Include empty subdirectories
                for dir_name in dirs:
                    dir_path = os.path.join(root, dir_name)
                    arcname = os.path.relpath(dir_path, parent_dir)
                    zf.write(dir_path, arcname)

                # Add all files
                for file_name in files:
                    file_path = os.path.join(root, file_name)
                    arcname = os.path.relpath(file_path, parent_dir)
                    zf.write(file_path, arcname)
    except Exception as e:
        print(e)
    finally:
        shutil.rmtree(output_publication)

    return site_fs_name + ".zip"

def deep_merge(defaults, overrides):
    result = defaults.copy()

    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value

    return result