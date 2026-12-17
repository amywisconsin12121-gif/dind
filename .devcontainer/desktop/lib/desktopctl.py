#!/usr/bin/env python3
"""Codespace desktop monitor.

Answers three questions at any moment, and after every stop:
  * How long until GitHub stops this Codespace (12-hour maximum lifetime)?
  * How much real disk space is left, and what is using it?
  * Why did the previous session end?

Subcommands
  boot         record a container start and explain how the previous one ended
  stopping     record that the container received a stop signal
  monitor      heartbeat loop: state, warnings, storage usage (root)
  panel        one line for the XFCE panel (genmon XML)
  status       full report
  why-stopped  explanation of the last stop (or --all for history)
  event        record an event (used by the memory guard hook)
  presence     report real desktop use to GitHub's idle timer through a terminal
  notify       show a desktop notification
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

DATA = Path(os.environ.get("DESKTOP_DATA", "/workspaces/.desktop"))
STATE = DATA / "state"
LOGS = DATA / "logs"
RUN = Path(os.environ.get("DESKTOP_RUN", "/run/desktop"))
USER = os.environ.get("DESKTOP_USER", "ubuntu")
HOME = Path(os.environ.get("DESKTOP_HOME", f"/home/{USER}"))
SCRATCH = Path(os.environ.get("DESKTOP_SCRATCH", "/tmp"))
CONTAINER_ID_FILE = Path(os.environ.get("DESKTOP_CONTAINER_ID_FILE", "/var/lib/desktop/container-id"))

LIFETIME = 12 * 3600          # GitHub stops every codespace after 12 hours.
LIFETIME_MARGIN = 15 * 60     # A stop this close to 12 hours is the lifetime limit.
HEARTBEAT_EVERY = 15
HISTORY_EVERY = 300
USAGE_EVERY = 600
PRESENCE_FRESH = 150          # presence task prints once a minute while in use
ACTIVE_IDLE = 120             # desktop counts as "in use" below this idle time
GB = 1000 ** 3
MB = 1000 ** 2


# ---------------------------------------------------------------- utilities

def now() -> float:
    return time.time()


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path: Path, obj, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def append_jsonl(path: Path, obj, max_bytes: int = 2 * 1024 * 1024) -> None:
    """Append one line; keep at most two files of max_bytes (bounded storage)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > max_bytes:
            os.replace(path, path.with_suffix(path.suffix + ".1"))
    except OSError:
        pass
    with open(path, "a") as fh:
        fh.write(json.dumps(obj, sort_keys=True) + "\n")


def read_jsonl(path: Path, limit: int = 200) -> list:
    rows = []
    for p in (path.with_suffix(path.suffix + ".1"), path):
        try:
            for line in p.read_text().splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        except OSError:
            continue
    return rows[-limit:]


def settings() -> dict:
    values = {}
    try:
        for line in (DATA / "settings.env").read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def setting_int(name: str, default: int | None) -> int | None:
    try:
        return int(settings().get(name, ""))
    except ValueError:
        return default


def fmt_bytes(n: float | None) -> str:
    if n is None:
        return "?"
    if n >= 100 * GB:
        return f"{n / GB:.0f} GB"
    if n >= GB:
        return f"{n / GB:.1f} GB"
    if n >= MB:
        return f"{n / MB:.0f} MB"
    return f"{n / 1000:.0f} KB"


def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def fmt_time(ts: float | None) -> str:
    if ts is None:
        return "?"
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(ts))


# ---------------------------------------------------------------- facts

def boot_id() -> str:
    # DESKTOP_BOOT_ID_FILE exists only for tests that simulate a machine restart.
    try:
        return Path(os.environ.get("DESKTOP_BOOT_ID_FILE", "/proc/sys/kernel/random/boot_id")).read_text().strip()
    except OSError:
        return "unknown"


def container_id() -> str:
    """Random id stored in the container's own filesystem.

    It survives a Codespace stop/start (same container) but not a rebuild
    (new container), which is how a rebuild is recognised."""
    try:
        value = CONTAINER_ID_FILE.read_text().strip()
        if value:
            return value
    except OSError:
        pass
    value = uuid.uuid4().hex
    CONTAINER_ID_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONTAINER_ID_FILE.write_text(value + "\n")
    return value


def pid1_start() -> float:
    """Wall-clock start time of the container (its PID 1)."""
    try:
        stat = Path("/proc/1/stat").read_text()
        fields = stat[stat.rindex(")") + 2:].split()
        start_ticks = int(fields[19])
        btime = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                     if line.startswith("btime "))
        return btime + start_ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, StopIteration, IndexError):
        return now()


def meminfo() -> dict:
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, rest = line.split(":", 1)
            info[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    return {"total": info.get("MemTotal"), "available": info.get("MemAvailable")}


def disk(path: Path) -> dict | None:
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = (st.f_blocks - st.f_bfree) * st.f_frsize
    return {"total": total, "free": free, "used": used, "dev": os.stat(path).st_dev}


def mount_fstype(path: Path) -> str | None:
    best, fstype = "", None
    try:
        target = os.path.realpath(path)
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            parts = line.split()
            mnt = parts[4]
            sep = parts.index("-")
            if (target == mnt or target.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
                best, fstype = mnt, parts[sep + 1]
    except (OSError, ValueError, IndexError):
        pass
    return fstype


def scratch_kind() -> str:
    """'disk' when /tmp is its own disk (Codespaces), 'ram' for tmpfs, 'shared' otherwise."""
    fstype = mount_fstype(SCRATCH)
    if fstype in ("tmpfs", "ramfs"):
        return "ram"
    try:
        if os.stat(SCRATCH).st_dev == os.stat(DATA).st_dev:
            return "shared"
    except OSError:
        return "shared"
    return "disk"


def guard_threshold(total: int | None) -> int:
    """Available memory below which the memory guard closes the largest app."""
    override = setting_int("MEMORY_GUARD_MIN_AVAILABLE_MB", None)
    if override:
        return override * 1024 * 1024
    total = total or 8 * GB
    return max(2048 * 1024 * 1024, int(total * 0.15))


def rdp_connections() -> int:
    count = 0
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) > 3 and parts[3] == "01" and parts[1].endswith(":0D3D"):
                count += 1
    return count


def x_displays() -> list[str]:
    displays = []
    try:
        uid = int(subprocess.run(["id", "-u", USER], capture_output=True, text=True).stdout)
    except ValueError:
        return displays
    for sock in Path("/tmp/.X11-unix").glob("X*"):
        try:
            if sock.stat().st_uid == uid:
                displays.append(":" + sock.name[1:])
        except OSError:
            continue
    return sorted(displays)


def desktop_idle_seconds() -> float | None:
    """Seconds since the last keyboard/mouse input in any desktop session."""
    best = None
    for display in x_displays():
        env = dict(os.environ, DISPLAY=display, XAUTHORITY=str(HOME / ".Xauthority"))
        try:
            out = subprocess.run(["xprintidle"], env=env, capture_output=True, text=True, timeout=5)
            ms = int(out.stdout.strip())
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
        best = ms / 1000 if best is None else min(best, ms / 1000)
    return best


def presence_seen() -> float | None:
    """Last time the activity task reported desktop use to GitHub."""
    try:
        return float((RUN / "presence").read_text().strip())
    except (OSError, ValueError):
        return None


def presence_task_alive(at: float | None = None) -> bool:
    """True when the activity task is running in a Codespace terminal."""
    try:
        seen = float((RUN / "presence-task").read_text().strip())
    except (OSError, ValueError):
        return False
    return (at or now()) - seen < 60


def codespace_started() -> float | None:
    cs = read_json(STATE / "codespace.json", {}) or {}
    return cs.get("started_at")


def lifetime_left(at: float | None = None) -> float | None:
    started = codespace_started()
    if started is None:
        return None
    return started + LIFETIME - (at or now())


def idle_timeout_minutes() -> int | None:
    value = setting_int("CODESPACE_IDLE_TIMEOUT_MINUTES", None)
    if value:
        return value
    cs = read_json(STATE / "codespace.json", {}) or {}
    return cs.get("idle_timeout_minutes")


def session_id() -> str | None:
    return (read_json(STATE / "session.json", {}) or {}).get("id")


# ---------------------------------------------------------------- notifications

def notify(title: str, body: str, urgency: str = "normal") -> bool:
    """Show a notification in the running desktop session, if any."""
    try:
        uid = int(subprocess.run(["id", "-u", USER], capture_output=True, text=True).stdout)
    except ValueError:
        return False
    bus = Path(f"/run/user/{uid}/bus")
    if not bus.exists():
        return False
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path={bus}",
           "XDG_RUNTIME_DIR": f"/run/user/{uid}", "HOME": str(HOME)}
    cmd = ["notify-send", "--app-name=Codespace", f"--urgency={urgency}", "--icon=dialog-warning", title, body]
    if os.geteuid() == 0:
        cmd = ["runuser", "-u", USER, "--"] + cmd
    try:
        return subprocess.run(cmd, env=env, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def record_event(kind: str, message: str, **extra) -> dict:
    event = {"time": now(), "session": session_id(), "type": kind, "message": message}
    event.update(extra)
    append_jsonl(LOGS / "events.jsonl", event)
    return event


# ---------------------------------------------------------------- stop explanation

def classify(prev: dict, hb: dict | None, stop: dict | None, cur: dict, guard: int | None = None,
             idle_timeout: int | None = None) -> dict:
    """Explain how the previous container session ended. Pure function: tested directly."""
    ended = (stop or {}).get("time") or (hb or {}).get("time")
    started = prev.get("codespace_started_at") or prev.get("container_started_at")
    ran = ended - started if (ended and started) else None
    graceful = stop is not None
    same_vm = cur.get("boot_id") == prev.get("boot_id")
    same_container = cur.get("container_id") == prev.get("container_id")
    details = []
    if ran is not None:
        details.append(f"The Codespace had been running for {fmt_duration(ran)} (since {fmt_time(started)}).")
    details.append("A normal stop signal was received." if graceful else
                   "No stop signal was received: the machine stopped without a normal shutdown.")

    idle = (hb or {}).get("desktop_idle")
    rdp = (hb or {}).get("rdp_connections")
    bridge = bool((hb or {}).get("presence_task"))
    mem_avail = (hb or {}).get("mem_available")
    disk_free = (hb or {}).get("disk_free")
    if hb:
        if idle is None:
            details.append("No desktop session was open at the last check.")
        else:
            details.append(f"Last keyboard/mouse input in the desktop: {fmt_duration(idle)} before the last check.")
        details.append(f"Remote Desktop connections at the last check: {rdp}.")
        details.append("The Codespace tab was open and reporting desktop use to GitHub."
                       if bridge else
                       "The Codespace tab was not reporting desktop use to GitHub (tab closed or activity task stopped).")
        details.append(f"Memory available: {fmt_bytes(mem_avail)}; persistent disk free: {fmt_bytes(disk_free)}.")

    def result(code, summary, confidence):
        return {"reason": code, "summary": summary, "confidence": confidence, "details": details,
                "ended_at": ended, "ran_for": ran, "graceful": graceful,
                "session": prev.get("id")}

    # A new container only appears when the Codespace is rebuilt (a stop keeps it).
    if not same_container:
        return result("rebuild", "The Codespace was rebuilt (its container was recreated). "
                      "Your home folder, password and settings were kept.", "certain")
    if ran is not None and ran >= LIFETIME - LIFETIME_MARGIN:
        return result("lifetime", "GitHub's 12-hour maximum lifetime: every codespace is stopped after "
                      "12 hours, even while you are using it. Start it again to continue.", "certain")
    if same_vm and same_container:
        details.append("The Codespace's machine itself kept running; only the container was restarted.")
    if hb is None:
        return result("unknown", "There is no record of the previous session's last minutes, so the cause "
                      "cannot be determined.", "unknown")

    threshold = (idle_timeout or 5) * 60
    if idle_timeout:
        details.append(f"Idle timeout setting: {idle_timeout} minutes.")
    if mem_avail is not None and guard and mem_avail < guard * 1.05 and not graceful:
        return result("memory", "Memory was almost exhausted just before the machine stopped. Close large "
                      "apps or browser tabs; the memory guard normally closes the largest app first.", "likely")
    if disk_free is not None and disk_free < 300 * MB:
        return result("disk-full", "The persistent disk was full just before the stop.", "likely")
    if idle is None or idle >= threshold or not rdp:
        what = ("Nobody was using the desktop" if idle is not None else "No desktop session was open")
        return result("idle-timeout", f"Idle timeout. {what} and GitHub saw no activity, so it stopped "
                      "the Codespace after your idle timeout period.", "likely" if graceful else "possible")
    if not bridge:
        return result("idle-timeout-not-visible", "Idle timeout while you were using the desktop. GitHub only "
                      "counts activity in the Codespace tab (VS Code), not Remote Desktop. Keep the Codespace "
                      "tab open so its activity task can report your desktop use.",
                      "likely" if graceful else "possible")
    if graceful:
        return result("stopped-by-github", "GitHub stopped the Codespace while the desktop was in use and "
                      "visible to GitHub. That happens when it is stopped from github.com/codespaces or another "
                      "device, when your Codespaces usage limit is reached (see github.com/settings/billing), "
                      "or during GitHub maintenance.", "likely")
    return result("abrupt", "The machine stopped without warning while the desktop was in use, with enough "
                  "memory and disk. Nothing inside the desktop caused it; this is a GitHub-side stop "
                  "(maintenance, host failure or usage limit).", "likely")


def cmd_boot(_args) -> int:
    for d in (STATE, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    cur_boot, cid, started = boot_id(), container_id(), pid1_start()
    cs = read_json(STATE / "codespace.json", {}) or {}
    if cs.get("boot_id") != cur_boot:
        cs = {"boot_id": cur_boot, "started_at": started}
    current = {"id": f"{cur_boot[:8]}-{cid[:8]}-{int(started)}", "boot_id": cur_boot, "container_id": cid,
               "container_started_at": started, "codespace_started_at": cs["started_at"]}
    prev = read_json(STATE / "session.json")
    old_cs = read_json(STATE / "codespace.json", {}) or {}
    if prev and old_cs.get("boot_id") == prev.get("boot_id") and old_cs.get("started_at"):
        prev["codespace_started_at"] = old_cs["started_at"]
    if prev and prev.get("id") != current["id"]:
        hb = read_json(STATE / "heartbeat.json")
        if hb and hb.get("session") != prev.get("id"):
            hb = None
        stop = read_json(STATE / "stopping.json")
        if stop and stop.get("session") != prev.get("id"):
            stop = None
        guard = guard_threshold((hb or {}).get("mem_total"))
        explanation = classify(prev, hb, stop, current, guard, idle_timeout_minutes())
        explanation["recorded_at"] = now()
        explanation["memory_guard_closed"] = [e.get("name") for e in read_jsonl(LOGS / "events.jsonl")
                                              if e.get("session") == prev.get("id") and e.get("type") == "memory-guard"]
        write_json(STATE / "last-stop.json", explanation)
        append_jsonl(LOGS / "sessions.jsonl", explanation)
    write_json(STATE / "codespace.json", cs)
    write_json(STATE / "session.json", current)
    print(f"Session {current['id']} started; Codespace started {fmt_time(cs['started_at'])}.")
    return 0


def cmd_stopping(args) -> int:
    write_json(STATE / "stopping.json", {"time": now(), "session": session_id(), "signal": args.signal})
    return 0


# ---------------------------------------------------------------- storage usage

def du(path: Path) -> int | None:
    try:
        out = subprocess.run(["nice", "-n", "19", "ionice", "-c", "3", "du", "-sxb", "--", str(path)],
                             capture_output=True, text=True, timeout=600)
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def measure_usage() -> dict:
    home_data = DATA / "home"
    usage = {"time": now(), "home": du(home_data),
             "trash": du(home_data / ".local/share/Trash"),
             "flatpak": du(home_data / ".local/share/flatpak"),
             "desktop_data": du(DATA)}
    ws = os.environ.get("DESKTOP_WORKSPACE") or (read_json(STATE / "setup.json", {}) or {}).get("workspace")
    if ws:
        usage["workspace"] = du(Path(ws))
    return {k: v for k, v in usage.items() if v is not None}


# ---------------------------------------------------------------- monitor

class Warnings:
    """Remembers which thresholds were already announced (each fires once per crossing)."""

    def __init__(self):
        self.fired: dict[str, float] = {}

    def once(self, key: str, active: bool, title: str, body: str, urgency: str = "normal",
             repeat: float | None = None) -> None:
        if not active:
            self.fired.pop(key, None)
            return
        last = self.fired.get(key)
        if last is not None and (repeat is None or now() - last < repeat):
            return
        if notify(title, body, urgency):
            self.fired[key] = now()
            record_event("warning", f"{title}: {body}", key=key)


def heartbeat() -> dict:
    mem = meminfo()
    d = disk(DATA) or {}
    s = disk(SCRATCH) or {}
    r = disk(Path("/")) or {}
    return {"time": now(), "session": session_id(), "mem_total": mem["total"],
            "mem_available": mem["available"], "disk_total": d.get("total"), "disk_free": d.get("free"),
            "disk_used": d.get("used"), "scratch_free": s.get("free"), "root_free": r.get("free"),
            "rdp_connections": rdp_connections(), "desktop_idle": desktop_idle_seconds(),
            "presence_at": presence_seen(), "presence_task": presence_task_alive(),
            "lifetime_left": lifetime_left()}


def cmd_monitor(args) -> int:
    RUN.mkdir(parents=True, exist_ok=True)
    warn = Warnings()
    last_history = 0.0
    last_usage = 0.0
    usage_proc = None
    while True:
        hb = heartbeat()
        write_json(STATE / "heartbeat.json", hb)
        if now() - last_history >= HISTORY_EVERY:
            append_jsonl(LOGS / "heartbeat.jsonl", hb)
            last_history = now()
        if usage_proc is None and now() - last_usage >= USAGE_EVERY:
            usage_proc = subprocess.Popen([sys.executable, __file__, "usage"])
            last_usage = now()
        if usage_proc is not None and usage_proc.poll() is not None:
            usage_proc = None

        left = hb["lifetime_left"]
        if left is not None:
            # Only the most urgent threshold crossed is announced.
            crossed = [m for m in (3, 10, 30) if left <= m * 60]
            for minutes in (3, 10, 30):
                key = f"lifetime-{minutes}"
                if crossed and minutes != crossed[0] and minutes in crossed:
                    warn.fired.setdefault(key, now())
                    continue
                warn.once(key, left <= minutes * 60,
                          f"Codespace stops in about {max(1, int(left // 60))} minutes",
                          "GitHub stops every codespace after 12 hours. Save your work now; "
                          "start it again from github.com/codespaces to continue.",
                          "normal" if minutes == 30 else "critical")
        free = hb["disk_free"]
        if free is not None:
            warn.once("disk-low", free < 3 * GB, "Persistent disk almost full",
                      f"Only {fmt_bytes(free)} left for your files. Empty the Trash or delete large files.")
            warn.once("disk-critical", free < 1 * GB, "Persistent disk is full",
                      f"Only {fmt_bytes(free)} left. Apps may fail to save files.", "critical")
        avail, total = hb["mem_available"], hb["mem_total"]
        if avail is not None:
            guard = guard_threshold(total)
            warn.once("memory-low", avail < guard + GB, "Memory almost full",
                      f"{fmt_bytes(avail)} available. If it drops below {fmt_bytes(guard)}, the largest app "
                      "(usually a browser tab) is closed to keep the Codespace running.", repeat=600)
        idle = hb["desktop_idle"]
        in_use = idle is not None and idle < 60 and hb["rdp_connections"]
        invisible = not hb["presence_task"]
        timeout = idle_timeout_minutes()
        when = f"after {timeout} minutes" if timeout else "when your idle timeout runs out"
        warn.once("presence", bool(in_use and invisible), "GitHub can't see that you're using the desktop",
                  "Keep this Codespace's browser tab (or VS Code) open. Otherwise GitHub's idle timeout "
                  f"stops the Codespace {when}, even while you work here.", repeat=3600)
        if args.once:
            return 0
        time.sleep(HEARTBEAT_EVERY)


def cmd_usage(_args) -> int:
    write_json(STATE / "usage.json", measure_usage())
    return 0


# ---------------------------------------------------------------- panel / status

def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def colour(text: str, level: int) -> str:
    if level >= 2:
        return f"<span foreground='#ff5555' weight='bold'>{esc(text)}</span>"
    if level == 1:
        return f"<span foreground='#ffb000'>{esc(text)}</span>"
    return esc(text)


def cmd_panel(_args) -> int:
    left = lifetime_left()
    mem = meminfo()
    d = disk(DATA) or {}
    parts = []
    if left is not None:
        parts.append(colour(f"⏱ {fmt_duration(left)} left", 2 if left < 15 * 60 else 1 if left < 3600 else 0))
    free = d.get("free")
    if free is not None:
        parts.append(colour(f"💾 {fmt_bytes(free)} free", 2 if free < GB else 1 if free < 3 * GB else 0))
    avail = mem.get("available")
    if avail is not None:
        guard = guard_threshold(mem.get("total"))
        parts.append(colour(f"🧠 {fmt_bytes(avail)} free", 2 if avail < guard else 1 if avail < guard + GB else 0))
    started = codespace_started()
    timeout = idle_timeout_minutes()
    visible = presence_task_alive()
    tip = []
    if started:
        tip.append(f"GitHub stops this Codespace at about {time.strftime('%H:%M', time.localtime(started + LIFETIME))} "
                   "(12-hour maximum lifetime).")
    tip.append(f"Idle timeout: {str(timeout) + ' minutes' if timeout else 'your setting at github.com/settings/codespaces'}. "
               "Only the Codespace tab counts as activity.")
    tip.append("The Codespace tab is open: GitHub sees your desktop use." if visible else
               "The Codespace tab is not open: GitHub can't see your desktop use, so the idle timeout runs.")
    if d:
        tip.append(f"Persistent disk (your files): {fmt_bytes(d.get('used'))} used of {fmt_bytes(d.get('total'))}, "
                   f"{fmt_bytes(free)} free.")
    s = disk(SCRATCH)
    if s and scratch_kind() == "disk":
        tip.append(f"Scratch disk (caches; erased when the Codespace stops): {fmt_bytes(s['free'])} free.")
    if mem.get("total"):
        tip.append(f"Memory: {fmt_bytes(avail)} available of {fmt_bytes(mem['total'])}.")
    tip.append("Click for the full report.")
    print(f"<txt> {'   '.join(parts)} </txt>")
    print(f"<tool>{esc(chr(10).join(tip))}</tool>")
    print("<txtclick>xfce4-terminal --hold --title=Codespace --command='desktop status'</txtclick>")
    return 0


def explain_text(exp: dict | None) -> str:
    if not exp:
        return "No previous session has been recorded yet."
    lines = [f"Previous session ended: {fmt_time(exp.get('ended_at'))}",
             f"Cause ({exp.get('confidence')}): {exp.get('summary')}"]
    for d in exp.get("details", []):
        lines.append(f"  - {d}")
    closed = exp.get("memory_guard_closed") or []
    if closed:
        lines.append(f"  - The memory guard closed: {', '.join(closed)}")
    return "\n".join(lines)


def cmd_why(args) -> int:
    if args.all:
        rows = read_jsonl(LOGS / "sessions.jsonl", 20)
        if not rows:
            print("No previous session has been recorded yet.")
        for exp in rows:
            print(explain_text(exp))
            print()
        return 0
    print(explain_text(read_json(STATE / "last-stop.json")))
    return 0


def cmd_status(args) -> int:
    if args.fresh:
        usage = measure_usage()
        try:
            write_json(STATE / "usage.json", usage)
        except PermissionError:
            # The desktop user can measure usage but the monitor owns the cache.
            pass
    else:
        usage = read_json(STATE / "usage.json", {}) or {}
    mem = meminfo()
    d = disk(DATA) or {}
    s = disk(SCRATCH)
    r = disk(Path("/"))
    left = lifetime_left()
    started = codespace_started()
    timeout = idle_timeout_minutes()
    visible = presence_task_alive()
    idle = desktop_idle_seconds() if os.geteuid() == 0 else None
    print("== Time")
    if started:
        print(f"Codespace started:   {fmt_time(started)}")
        print(f"GitHub stops it at:  {fmt_time(started + LIFETIME)}  ({fmt_duration(left)} left, 12-hour maximum)")
    print(f"Idle timeout:        {str(timeout) + ' minutes' if timeout else 'see github.com/settings/codespaces (default 30 minutes)'}")
    print(f"GitHub sees desktop use: {'yes (Codespace tab open)' if visible else 'NO - open the Codespace tab so the idle timeout does not stop it while you work'}")
    if idle is not None:
        print(f"Last desktop input:  {fmt_duration(idle)} ago")
    print(f"Remote Desktop connections: {rdp_connections()}")
    print()
    print("== Storage (real numbers, no virtual disks)")
    if d:
        print(f"Persistent disk:     {fmt_bytes(d['used'])} used of {fmt_bytes(d['total'])}, {fmt_bytes(d['free'])} free")
        for key, label in (("home", "  your home folder"), ("trash", "    in the Trash"),
                           ("flatpak", "    Flatpak apps"), ("workspace", "  repository folder")):
            if key in usage:
                print(f"{label + ':':<21}{fmt_bytes(usage[key])}")
        if usage.get("time"):
            print(f"  (folder sizes measured {fmt_duration(now() - usage['time'])} ago; 'desktop status --fresh' remeasures)")
    if s:
        kind = scratch_kind()
        note = {"disk": "erased when the Codespace stops; holds app caches",
                "ram": "in memory; caches stay in your home folder",
                "shared": "same disk as your files; caches stay in your home folder"}[kind]
        print(f"Scratch (/tmp):      {fmt_bytes(s['free'])} free of {fmt_bytes(s['total'])} ({note})")
    if r and d and r.get("dev") != d.get("dev"):
        print(f"System disk (/):     {fmt_bytes(r['free'])} free (apps installed with apt)")
    print()
    print("== Memory")
    if mem.get("total"):
        guard = guard_threshold(mem["total"])
        print(f"Available:           {fmt_bytes(mem['available'])} of {fmt_bytes(mem['total'])}")
        print(f"Memory guard:        closes the largest desktop app if available memory drops below {fmt_bytes(guard)}")
    events = [e for e in read_jsonl(LOGS / "events.jsonl", 50) if e.get("type") == "memory-guard"][-3:]
    for e in events:
        print(f"  {fmt_time(e['time'])}: closed {e.get('name')}")
    print()
    print("== Last stop")
    print(explain_text(read_json(STATE / "last-stop.json")))
    return 0


# ---------------------------------------------------------------- events, presence

FRIENDLY_NAMES = {
    "Web Content": "a Firefox tab", "Isolated Web Co": "a Firefox tab", "WebExtensions": "Firefox add-ons",
    "firefox-bin": "Firefox", "firefox": "Firefox", "soffice.bin": "LibreOffice", "Privileged Cont": "a Firefox tab",
    "RDD Process": "Firefox media decoding", "thunderbird-bin": "Thunderbird", "mousepad": "Mousepad",
}


def cmd_event(args) -> int:
    if args.type == "memory-guard":
        raw = os.environ.get("EARLYOOM_NAME") or args.name or "an app"
        name = FRIENDLY_NAMES.get(raw, raw)
        pid = os.environ.get("EARLYOOM_PID") or args.pid
        record_event("memory-guard", f"Closed {name} (process {raw}, pid {pid}) because memory was almost full.",
                     name=name, process=raw, pid=pid)
        notify("Memory was almost full",
               f"{name} was closed to keep the Codespace running. Reopen it when you need it; "
               "close other large apps or tabs first.", "critical")
        return 0
    record_event(args.type, args.message or "")
    return 0


def cmd_presence(args) -> int:
    """Print a line once a minute while the desktop is really in use.

    Run in a VS Code terminal of the Codespace. GitHub's idle timer counts terminal
    output, so it then sees desktop use; when nobody uses the desktop this prints
    nothing and the idle timeout counts down as normal."""
    RUN.mkdir(parents=True, exist_ok=True)
    last_print = 0.0
    state = None
    print("Desktop activity reporter: GitHub's idle timer will count your Remote Desktop use.")
    print("It prints a line once a minute only while you use the desktop. Keep this tab open.")
    sys.stdout.flush()
    while True:
        (RUN / "presence-task").write_text(f"{now()}\n")
        idle = desktop_idle_seconds()
        active = idle is not None and idle < ACTIVE_IDLE
        if active:
            if now() - last_print >= args.interval:
                print(time.strftime("%H:%M") + "  desktop in use", flush=True)
                last_print = now()
                (RUN / "presence").write_text(f"{now()}\n")
        elif state is not False:
            print(time.strftime("%H:%M") + "  desktop idle: the idle timeout is counting", flush=True)
        state = active
        if args.once:
            return 0
        time.sleep(15)


def cmd_set_idle_timeout(args) -> int:
    cs = read_json(STATE / "codespace.json", {}) or {}
    cs["idle_timeout_minutes"] = args.minutes
    write_json(STATE / "codespace.json", cs)
    return 0


def cmd_notify(args) -> int:
    return 0 if notify(args.title, args.body, args.urgency) else 1


def main(argv=None) -> int:
    os.umask(0o022)
    p = argparse.ArgumentParser(prog="desktopctl")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("boot")
    s = sub.add_parser("stopping")
    s.add_argument("--signal", default="TERM")
    s = sub.add_parser("monitor")
    s.add_argument("--once", action="store_true")
    sub.add_parser("usage")
    sub.add_parser("panel")
    s = sub.add_parser("status")
    s.add_argument("--fresh", action="store_true")
    s = sub.add_parser("why-stopped")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("event")
    s.add_argument("type")
    s.add_argument("--name")
    s.add_argument("--pid")
    s.add_argument("--message")
    s = sub.add_parser("presence")
    s.add_argument("--interval", type=int, default=60)
    s.add_argument("--once", action="store_true")
    s = sub.add_parser("set-idle-timeout")
    s.add_argument("minutes", type=int)
    s = sub.add_parser("notify")
    s.add_argument("title")
    s.add_argument("body")
    s.add_argument("--urgency", default="normal")
    args = p.parse_args(argv)
    handler = {"boot": cmd_boot, "stopping": cmd_stopping, "monitor": cmd_monitor, "usage": cmd_usage,
               "panel": cmd_panel, "status": cmd_status, "why-stopped": cmd_why, "event": cmd_event,
               "presence": cmd_presence, "notify": cmd_notify,
               "set-idle-timeout": cmd_set_idle_timeout}[args.cmd]
    try:
        return handler(args)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
