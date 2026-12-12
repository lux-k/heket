# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import sys
from pathlib import Path
from datetime import datetime, timedelta
import pyzipper
import getpass
import os
import subprocess
import shlex

parent_dir = str(Path(__file__).resolve().parent.parent)

if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

if len(sys.argv) == 1:
    print("Require the backup snapshot to proceed")
    sys.exit(1)

snapshot_file = Path(sys.argv[1])
print("Snapshot file is", snapshot_file)
if not snapshot_file.exists():
    print("File does not exist")
    sys.exit(1)

recover_folder = "heket_recover_" + datetime.now().isoformat()[:19].replace(":","_")
print("Recovering to", recover_folder)

os.makedirs(recover_folder, exist_ok=True)

with pyzipper.ZipFile(snapshot_file, "r") as archive:
    encrypted = any(
        entry.flag_bits & 0x1
        for entry in archive.infolist()
    )

key = None

if encrypted:
    print("The snap shot file is encrypted.")
    key = getpass.getpass("Input key: ")

print("Validating snapshot...")

with pyzipper.AESZipFile(snapshot_file, "r") as archive:
    archive.setpassword(key.encode("utf-8"))

    try:
        bad_file = archive.testzip()

        if bad_file is None:
            print("Archive validated successfully")
        else:
            print(f"Corrupt file: {bad_file}")
            sys.exit(1)

    except RuntimeError:
        print("Unable to decrypt archive")
        sys.exit(1)

    archive.extractall(path=recover_folder)

if key is not None:
    with open(os.path.join(recover_folder,"backup_key.txt"), "w", encoding="utf-8") as file:
        file.write(key)

#at this point the config and database is back.. we need the files from the manifest
#first, though, we need the storage config from the restored config

#set the environment to rebase to the recovery folder
os.environ["HEKET_DATA_DIR"] = recover_folder

#and instantiate the configuration based on that
import heket_config

env = heket_config.get_rclone_env()

com = [ "rclone", "copy", "--immutable", os.path.join(env.get("REMOTE"), "backup"), recover_folder,
        "--files-from-raw",os.path.join(recover_folder,"manifest"),
        "--stats", "1m", "--stats-one-line", "--log-level", "INFO",
        *shlex.split(heket_config.STORAGE_RCLONE or "") ]

subprocess.run(com, check=True, env=env)