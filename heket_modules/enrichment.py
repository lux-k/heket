# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import heket_common
import turtlepond.dates
import requests
import os
from pathlib import Path
import json
import heket_config

def enrich_wikipedia(label_name):
    conn = heket_common.get_db()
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
                        print(data["query"]["pages"][0]["imageinfo"][0]['extmetadata'])
                        cache["img_license"] = data["query"]["pages"][0]["imageinfo"][0]['extmetadata']["Artist"]["value"] + f", <a href=\"{data['query']['pages'][0]['imageinfo'][0]['extmetadata']['LicenseUrl']['value']}\">{data['query']['pages'][0]['imageinfo'][0]['extmetadata']['LicenseShortName']['value']}</a>."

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

        cur.execute("""insert into class_enrichment (source, label_name, last_update_ts, data) values (?,?,?,?) on conflict(source, label_name) do update set last_update_ts = excluded.last_update_ts, data = excluded.data""", ['wikipedia', label_name, turtlepond.dates.get_epoch(), json.dumps(cache)])
        conn.commit()
        return cache
    else:
        return json.loads(row[1])