#!/usr/bin/env bash
# Shared settings for the Codespace desktop tools (sourced by the other scripts).
# shellcheck disable=SC2034
set -Eeuo pipefail

DESKTOP_ROOT=/opt/desktop
DESKTOP_DATA=${DESKTOP_DATA:-/workspaces/.desktop}
DESKTOP_USER=${DESKTOP_USER:-ubuntu}
DESKTOP_HOME=/home/$DESKTOP_USER
DESKTOP_RUN=/run/desktop
DESKTOP_SCRATCH=${DESKTOP_SCRATCH:-/tmp}
STATE=$DESKTOP_DATA/state
LOGS=$DESKTOP_DATA/logs
SECRETS=$DESKTOP_DATA/secrets
PACKAGES=$DESKTOP_DATA/packages
export DESKTOP_DATA DESKTOP_USER DESKTOP_SCRATCH

ctl() { python3 "$DESKTOP_ROOT/lib/desktopctl.py" "$@"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
info() { printf '%s\n' "$*"; }
need_root() { [[ $(id -u) == 0 ]] || fail "Run this as root (or with sudo)."; }
desktop_uid() { id -u "$DESKTOP_USER"; }

# Read a value from settings.env without executing the file.
setting() {
    local key=$1 default=${2:-} line value
    if [[ -r $DESKTOP_DATA/settings.env ]]; then
        while IFS= read -r line; do
            [[ $line =~ ^[[:space:]]*${key}[[:space:]]*=(.*)$ ]] || continue
            value=${BASH_REMATCH[1]}
            value=${value#"${value%%[![:space:]]*}"}
            value=${value%"${value##*[![:space:]]}"}
            value=${value#[\"\']}
            value=${value%[\"\']}
        done < "$DESKTOP_DATA/settings.env"
    fi
    printf '%s' "${value:-$default}"
}

# Start a daemon in its own session so lifecycle shells cannot take it down
# when they exit (Codespaces runs lifecycle commands in short-lived shells).
# fd 9 is the desktop command lock; daemons must not inherit (and hold) it.
spawn() {
    local log=$1; shift
    nohup setsid --fork "$@" >> "$log" 2>&1 < /dev/null 9>&-
}

running() { pgrep -x "$1" > /dev/null 2>&1; }
