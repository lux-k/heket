#!/usr/bin/env bash
# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only
set -e

INSTALL_DIR="/opt/heket"

cd "$INSTALL_DIR"

CURRENT="$(git describe --tags --exact-match HEAD)"

LATEST="$(
    git ls-remote --tags --refs origin |
    awk -F/ '{print $3}' |
    sort -V |
    tail -n 1
)"

[[ -n "$LATEST" ]] || {
    echo "Could not determine latest Heket release."
    exit 1
}

echo "Installed Heket: $CURRENT"
echo "Latest Heket:    $LATEST"

if [[ "$CURRENT" == "$LATEST" ]]; then
    echo "Heket is already current."
    exit 0
fi

echo "Updating Heket $CURRENT -> $LATEST"

git fetch \
    --depth 1 \
    origin \
    "refs/tags/${LATEST}:refs/tags/${LATEST}"

git checkout "$LATEST"

/opt/heket-env/bin/pip install -r requirements.txt

echo "Performing privileged system migration tasks..."
/opt/heket/migration/system.sh $CURRENT $LATEST

echo "Heket updated to $LATEST"
systemctl restart heket.service
