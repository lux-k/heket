import sys
from pathlib import Path
import json

parent_dir = str(Path(__file__).resolve().parent.parent)

if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

import heket_common

CONN = heket_common.get_db()
curr = CONN.cursor()

curr.execute("""ALTER TABLE sources ADD COLUMN retention_days INTEGER DEFAULT 3""")

curr.execute("select source_id, config from sources")

rows = curr.fetchall()

for r in rows:
    j = json.loads(r[1])
    j["retention"] = 3
    curr.execute("update sources set config = ? where source_id = ?", [json.dumps(j), r[0]])

CONN.commit()
CONN.close()