#!/usr/bin/env python3
"""Tune xrdp 0.10 for a Codespace: TLS, bigger TCP buffers, Xorg sessions only,
sessions kept on disconnect, logs in /var/log (no syslog daemon in a container)."""
import re
from pathlib import Path


def edit(path, sets, drop_sections=(), replace_lines=()):
    lines = Path(path).read_text().splitlines()
    out, section, skip, seen = [], None, False, set()

    def flush_missing(sec):
        for key, value in sets.get(sec, {}).items():
            if (sec, key) not in seen:
                out.append(f"{key}={value}")
                seen.add((sec, key))

    for line in lines:
        m = re.match(r"^\[([^\]]+)\]\s*$", line)
        if m:
            if section is not None and not skip:
                flush_missing(section)
            section = m.group(1)
            skip = section in drop_sections
            if not skip:
                out.append(line)
            continue
        if skip:
            continue
        for old, new in replace_lines:
            if line.strip() == old:
                line = new
        km = re.match(r"^([A-Za-z0-9_]+)\s*=", line)
        if km and section in sets and km.group(1) in sets[section]:
            key = km.group(1)
            if (section, key) in seen:
                continue
            line = f"{key}={sets[section][key]}"
            seen.add((section, key))
        out.append(line)
    if section is not None and not skip:
        flush_missing(section)
    for sec, values in sets.items():
        if any((sec, k) not in seen for k in values):
            out.append(f"[{sec}]")
            flush_missing(sec)
    Path(path).write_text("\n".join(out) + "\n")


edit("/etc/xrdp/xrdp.ini", {
    "Globals": {
        "port": "3389",
        "security_layer": "negotiate",
        "crypt_level": "high",
        "certificate": "/etc/xrdp/cert.pem",
        "key_file": "/etc/xrdp/key.pem",
        "ssl_protocols": "TLSv1.2, TLSv1.3",
        "tcp_nodelay": "true",
        "tcp_keepalive": "true",
        # Larger socket buffers remove most lag on high-latency links.
        "tcp_send_buffer_bytes": "4194304",
        "tcp_recv_buffer_bytes": "6291456",
        "max_bpp": "32",
        "bitmap_cache": "true",
        "bitmap_compression": "true",
        "bulk_compression": "true",
        "use_fastpath": "both",
        "autorun": "Xorg",
        "ls_title": "Ubuntu desktop (Codespace)",
    },
    "Logging": {"LogFile": "/var/log/xrdp.log", "EnableSyslog": "false"},
}, drop_sections=("Xvnc", "vnc-any", "neutrinordp-any"))

edit("/etc/xrdp/sesman.ini", {
    "Security": {"AllowRootLogin": "false"},
    "Sessions": {
        "MaxSessions": "4",
        # Disconnecting keeps your session and apps running; reconnecting resumes it.
        "KillDisconnected": "false",
        "DisconnectedTimeLimit": "0",
        "IdleTimeLimit": "0",
        "Policy": "Default",
    },
    "Logging": {"LogFile": "/var/log/xrdp-sesman.log", "EnableSyslog": "false"},
    "ChansrvLogging": {"EnableSyslog": "false"},
}, drop_sections=("Xvnc", "SessionVariables"),
    replace_lines=(("param=.xorgxrdp.%s.log", "param=/tmp/.xorgxrdp.%s.log"),))
