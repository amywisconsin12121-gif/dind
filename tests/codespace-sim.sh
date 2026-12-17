#!/usr/bin/env bash
# Run the desktop image locally the way GitHub Codespaces runs it, for testing.
#
#   tests/codespace-sim.sh create   build + create the container, run lifecycle commands
#   tests/codespace-sim.sh stop     graceful stop (like a Codespace stop / idle timeout)
#   tests/codespace-sim.sh kill     abrupt stop (no stop signal)
#   tests/codespace-sim.sh start    start again (like resuming a Codespace)
#   tests/codespace-sim.sh rebuild  recreate the container, keep /workspaces (like a rebuild)
#   tests/codespace-sim.sh destroy  remove everything
#
# /workspaces is a persistent folder and /tmp a separate volume, as in Codespaces.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
NAME=${SIM_NAME:-codespace-desktop-sim}
IMAGE=${SIM_IMAGE:-codespace-desktop:test}
WS=${SIM_WORKSPACES:-$PWD/.sim/workspaces}
REPO_NAME=$(basename "$PWD")
SIMDIR=${WS%/}.sim
# A real Codespace stop shuts the machine down, so its kernel boot id changes.
new_boot_id() { mkdir -p "$SIMDIR"; cat /proc/sys/kernel/random/uuid > "$SIMDIR/boot_id"; }

lifecycle() {
    # Codespaces adds a login script that reads variables unset in a desktop session.
    docker exec "$NAME" sh -c 'printf "%s\n" "[ -n \"\$SSH_CONNECTION\" ] && true" > /etc/profile.d/codespaces.sh'
    docker exec "$NAME" desktop setup --workspace "/workspaces/$REPO_NAME"   # onCreateCommand
    docker exec "$NAME" desktop restore-packages                            # postCreateCommand
    docker exec "$NAME" desktop start                                       # postStartCommand
}

# Like Codespaces: /workspaces is its own 32 GB filesystem, /tmp another disk.
ensure_workspaces_fs() {
    mkdir -p "$WS"
    mountpoint -q "$WS" && return 0
    local img=${WS%/}.img
    if [[ ! -f $img ]]; then
        truncate -s 32G "$img"
        mkfs.ext4 -q -F "$img"
    fi
    mount -o loop "$img" "$WS" 2>/dev/null || mount -t tmpfs -o size=32g tmpfs "$WS"
}

create_container() {
    ensure_workspaces_fs
    [[ -s $SIMDIR/boot_id ]] || new_boot_id
    if [[ ! -d $WS/$REPO_NAME ]]; then
        # The default destination is inside .sim. Exclude it before copying,
        # along with local Git metadata and the desktop home shortcut.
        local stage rel
        stage=$(mktemp -d "$WS/.repo.XXXXXXXX")
        rel=$(realpath --relative-to="$PWD" "$WS")
        tar --exclude=./.sim --exclude=./.git --exclude=./desktop-home \
            --exclude="./$rel" --exclude="./$rel.img" --exclude="./$rel.sim" -cf - . |
            tar -C "$stage" -xf -
        mv -T "$stage" "$WS/$REPO_NAME"
    fi
    # shellcheck disable=SC2086  # SIM_DOCKER_ARGS is meant to split into arguments
    docker run -d --name "$NAME" --hostname codespaces-sim --privileged --init --shm-size=2g \
        -e TZ=Asia/Amman -e DESKTOP_DATA=/workspaces/.desktop -e CODESPACE_NAME=sim-codespace \
        -v "$WS:/workspaces" --mount "type=volume,src=$NAME-tmp,dst=/tmp" \
        -v "$SIMDIR:/sim:ro" -e DESKTOP_BOOT_ID_FILE=/sim/boot_id \
        ${SIM_DOCKER_ARGS:-} "$IMAGE" > /dev/null
}

case ${1:-} in
    create)
        if [[ ${SIM_BUILD:-1} == 1 ]]; then docker build -t "$IMAGE" .devcontainer; fi
        create_container
        lifecycle ;;
    stop) docker stop --time 10 "$NAME" > /dev/null ;;
    kill) docker kill --signal KILL "$NAME" > /dev/null ;;
    start)
        # Codespaces clears /tmp whenever a codespace stops.
        docker run --rm --entrypoint sh -v "$NAME-tmp:/t" "$IMAGE" -c 'rm -rf /t/* /t/.[!.]*' || true
        new_boot_id
        docker start "$NAME" > /dev/null
        docker exec "$NAME" desktop start ;;
    rebuild)
        docker stop --time 10 "$NAME" > /dev/null || true
        docker rm "$NAME" > /dev/null
        create_container
        lifecycle ;;
    destroy)
        docker rm -f "$NAME" > /dev/null 2>&1 || true
        docker volume rm -f "$NAME-tmp" > /dev/null 2>&1 || true
        umount "$WS" 2>/dev/null || true
        rm -rf "$WS" "${WS%/}.img" "$SIMDIR" ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
esac
