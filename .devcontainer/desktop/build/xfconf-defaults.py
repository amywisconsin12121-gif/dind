#!/usr/bin/env python3
"""Set system-wide XFCE defaults inside the packaged xfconf channel files."""
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path("/etc/xdg/xfce4/xfconf/xfce-perchannel-xml")


def set_props(channel, values):
    path = BASE / f"{channel}.xml"
    if path.exists():
        tree = ET.parse(path)
        root = tree.getroot()
    else:
        root = ET.Element("channel", name=channel, version="1.0")
        tree = ET.ElementTree(root)
    for prop_path, (ptype, value) in values.items():
        node = root
        parts = prop_path.strip("/").split("/")
        for i, name in enumerate(parts):
            child = next((c for c in node.findall("property") if c.get("name") == name), None)
            if child is None:
                child = ET.SubElement(node, "property", name=name, type="empty")
            node = child
        if ptype == "array":
            node.set("type", "array")
            node.attrib.pop("value", None)
            for child in list(node):
                node.remove(child)
            for vtype, v in value:
                ET.SubElement(node, "value", type=vtype, value=v)
            continue
        node.set("type", ptype)
        node.set("value", value)
    ET.indent(tree)
    tree.write(path, encoding="UTF-8", xml_declaration=True)


set_props("xsettings", {
    "/Net/ThemeName": ("string", "Greybird-dark"),
    "/Net/IconThemeName": ("string", "elementary-xfce-dark"),
    "/Gtk/FontName": ("string", "Noto Sans 10"),
    "/Gtk/MonospaceFontName": ("string", "Noto Sans Mono 10"),
    "/Gtk/CursorThemeName": ("string", "Adwaita"),
    "/Xft/Antialias": ("int", "1"),
    "/Xft/Hinting": ("int", "1"),
    "/Xft/HintStyle": ("string", "hintslight"),
    "/Xft/RGBA": ("string", "rgb"),
    "/Net/EnableEventSounds": ("bool", "false"),
    "/Net/EnableInputFeedbackSounds": ("bool", "false"),
})

set_props("xfce4-session", {
    # Start fresh at each login instead of restoring stale windows.
    "/general/SaveOnExit": ("bool", "false"),
    "/shutdown/LockScreen": ("bool", "false"),
    "/shutdown/ShowSuspend": ("bool", "false"),
    "/shutdown/ShowHibernate": ("bool", "false"),
    "/shutdown/ShowHybridSleep": ("bool", "false"),
    "/shutdown/ShowSwitchUser": ("bool", "false"),
})

set_props("xfce4-desktop", {
    "/desktop-icons/file-icons/show-filesystem": ("bool", "false"),
    "/desktop-icons/file-icons/show-removable": ("bool", "false"),
    "/desktop-icons/file-icons/show-home": ("bool", "true"),
    "/desktop-icons/file-icons/show-trash": ("bool", "true"),
})

set_props("xfce4-notifyd", {
    "/notify-location": ("string", "top-right"),
    "/expire-timeout": ("int", "10"),
})

set_props("xfce4-screensaver", {
    "/saver/enabled": ("bool", "false"),
    "/lock/enabled": ("bool", "false"),
})

set_props("thunar", {
    "/misc-thumbnail-mode": ("string", "THUNAR_THUMBNAIL_MODE_ONLY_LOCAL"),
})

# Solid background: costs almost nothing to send over Remote Desktop.
backdrop = {}
for monitor in ("monitorrdp0", "monitorrdp1", "monitor0", "monitor1"):
    base = f"/backdrop/screen0/{monitor}/workspace0"
    backdrop[f"{base}/color-style"] = ("int", "0")
    backdrop[f"{base}/image-style"] = ("int", "0")
    backdrop[f"{base}/rgba1"] = ("array", [("double", "0.149"), ("double", "0.196"), ("double", "0.247"),
                                           ("double", "1.0")])
set_props("xfce4-desktop", backdrop)
