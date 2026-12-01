#!/usr/bin/env bash
# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

set -euo pipefail

HEKET_SOURCE_ROOT="/opt/heket-data/recordings/unprocessed"

usage() {
    echo "Usage:" >&2
    echo "  $0 mount <device> <source_id>" >&2
    echo "  $0 umount <source_id>" >&2
    echo >&2
    echo "Examples:" >&2
    echo "  sudo $0 mount mmcblk0p1 3" >&2
    echo "  sudo $0 umount 3" >&2
    exit 2
}

[[ $# -ge 1 ]] || usage

COMMAND="$1"

#
# Must be invoked through sudo by a non-root user.
#
[[ -n "${SUDO_UID:-}" && "$SUDO_UID" != "0" ]] || {
    echo "This command must be invoked through sudo by the Heket user." >&2
    exit 1
}

unmount_source() {
    local SOURCE_ID="$1"
    local SOURCE_DIR="${HEKET_SOURCE_ROOT}/${SOURCE_ID}"
    local MOUNTPOINT="${SOURCE_DIR}/mount"

    [[ "$SOURCE_ID" =~ ^[0-9]+$ ]] || {
        echo "Invalid source ID: $SOURCE_ID" >&2
        return 2
    }

    [[ -d "$SOURCE_DIR" ]] || {
        echo "Heket source directory does not exist: $SOURCE_DIR" >&2
        return 1
    }

    if ! mountpoint -q "$MOUNTPOINT"; then
        echo "Nothing is mounted at $MOUNTPOINT" >&2
        return 0
    fi

    local ACTUAL_TARGET
    ACTUAL_TARGET="$(findmnt -n -o TARGET --target "$MOUNTPOINT")" || return 1

    case "$ACTUAL_TARGET" in
        "${HEKET_SOURCE_ROOT}/"[0-9]*/mount)
            ;;
        *)
            echo "Refusing to unmount target outside Heket namespace: $ACTUAL_TARGET" >&2
            return 1
            ;;
    esac

    echo "Unmounting $ACTUAL_TARGET"
    umount "$ACTUAL_TARGET"
}

case "$COMMAND" in

    mount)
        #
        # mount <device> <source_id>
        #
        [[ $# -eq 3 ]] || usage

        DEVICE="$2"
        SOURCE_ID="$3"

        #
        # Only accept a device basename. The caller cannot supply
        # an arbitrary filesystem path.
        #
        [[ "$DEVICE" =~ ^[A-Za-z0-9]+$ ]] || {
            echo "Invalid device name: $DEVICE" >&2
            exit 2
        }

        [[ "$SOURCE_ID" =~ ^[0-9]+$ ]] || {
            echo "Invalid source ID: $SOURCE_ID" >&2
            exit 2
        }

        DEV="/dev/${DEVICE}"
        SOURCE_DIR="${HEKET_SOURCE_ROOT}/${SOURCE_ID}"
        MOUNTPOINT="${SOURCE_DIR}/mount"

        #
        # The supplied device must actually be a block device.
        #
        [[ -b "$DEV" ]] || {
            echo "$DEV is not a block device." >&2
            exit 1
        }

        #
        # Heket must already know about this source. The privileged
        # helper will not manufacture arbitrary source directories.
        #
        [[ -d "$SOURCE_DIR" ]] || {
            echo "Heket source directory does not exist: $SOURCE_DIR" >&2
            exit 1
        }

        mkdir -p "$MOUNTPOINT"

        #
        # Don't mount over an existing filesystem.
        #
        if mountpoint -q "$MOUNTPOINT"; then
            echo "Something is already mounted at $MOUNTPOINT" >&2
            exit 1
        fi

        echo "Mounting $DEV read-only at $MOUNTPOINT for UID $SUDO_UID"

        mount \
            -o "ro,uid=${SUDO_UID}" \
            "$DEV" \
            "$MOUNTPOINT"
        ;;

    umount)
        #
        # umount <source_id>
        #
        # No device is accepted here. The source ID completely
        # determines the only mountpoint this operation may touch.
        #
        [[ $# -eq 2 ]] || usage
        unmount_source "$2" || exit 1
        ;;

    format)
        [[ $# -eq 2 ]] || usage

        SOURCE_ID="$2"
        MOUNTPOINT="${HEKET_SOURCE_ROOT}/${SOURCE_ID}/mount"

        [[ "$SOURCE_ID" =~ ^[0-9]+$ ]] || {
            echo "Invalid source ID: $SOURCE_ID" >&2
            exit 2
        }

        # Determine which device is mounted here.
        DEVICE="$(findmnt -n -o SOURCE --mountpoint "$MOUNTPOINT")" || exit 1

        [[ -b "$DEVICE" ]] || {
            echo "Not a block device: $DEVICE" >&2
            exit 1
        }

        # Unmount using the same validated logic.
        unmount_source "$SOURCE_ID" || exit 1

        # Determine capacity in bytes.
        SIZE="$(lsblk -b -n -o SIZE "$DEVICE")" || exit 1

        if (( SIZE <= 34359738368 )); then
            echo "Formatting $DEVICE as FAT32"
        #    mkfs.vfat -F 32 "$DEVICE"
        else
            echo "Formatting $DEVICE as exFAT"
        #    mkfs.exfat "$DEVICE"
        fi

        sync
        ;;

    *)
        usage
        ;;

esac