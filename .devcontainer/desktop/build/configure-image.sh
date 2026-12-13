#!/usr/bin/env bash
# Image build step: install the desktop tools and system-wide defaults.
set -Eeuxo pipefail
D=/opt/desktop

chmod 0755 "$D"/bin/* "$D/lib/memory-guard-hook" "$D/lib/record-packages"
ln -sfn "$D/bin/desktop" /usr/local/bin/desktop
ln -sfn "$D/bin/start-tailscale" /usr/local/bin/start-tailscale

# Desktop user (Ubuntu images ship "ubuntu", uid 1000) with passwordless sudo.
id ubuntu > /dev/null 2>&1 || useradd --create-home --uid 1000 --shell /bin/bash ubuntu
usermod --shell /bin/bash --append --groups sudo,audio,video ubuntu
printf 'ubuntu ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/desktop
chmod 0440 /etc/sudoers.d/desktop
visudo -cf /etc/sudoers.d/desktop

# Remote Desktop server.
python3 "$D/build/configure-xrdp.py"
install -m 0755 "$D/defaults/xrdp/startwm.sh" /etc/xrdp/startwm.sh
# The package's TLS key would be identical in every image built from this file;
# each Codespace generates its own on first start instead.
rm -f /etc/xrdp/cert.pem /etc/xrdp/key.pem /etc/xrdp/rsakeys.ini

# XFCE defaults (users can change everything; their changes live in their home).
install -m 0644 "$D"/defaults/xfconf/*.xml /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/
python3 "$D/build/xfconf-defaults.py"
install -m 0644 "$D/defaults/mimeapps.list" /etc/xdg/mimeapps.list
# Start menu: favourites that are installed; no lock screen or user switching here.
wm=/etc/xdg/xfce4/whiskermenu/defaults.rc
install -d "$(dirname "$wm")"
touch "$wm"
grep -vE '^(favorites|show-command-lockscreen|show-command-switchuser)=' "$wm" > "$wm.new" || true
printf '%s\n' \
    'favorites=firefox.desktop,xfce4-file-manager.desktop,xfce4-terminal-emulator.desktop,libreoffice-writer.desktop,libreoffice-calc.desktop,org.xfce.mousepad.desktop' \
    'show-command-lockscreen=false' 'show-command-switchuser=false' >> "$wm.new"
mv "$wm.new" "$wm"
printf 'WebBrowser=firefox\nFileManager=thunar\nTerminalEmulator=xfce4-terminal\n' > /etc/xdg/xfce4/helpers.rc

# Autostart programs that need hardware or systemd, which a container has not.
for name in xfce4-power-manager light-locker xscreensaver xfce4-screensaver blueman nm-applet \
            print-applet gnome-keyring-pkcs11 gnome-keyring-secrets gnome-keyring-ssh \
            org.gnome.SettingsDaemon.Power update-notifier geoclue-demo-agent polkit-gnome-authentication-agent-1 \
            xdg-user-dirs-gtk-update xfce-polkit; do
    rm -f "/etc/xdg/autostart/$name.desktop"
done

# Phone, camera and USB-disk monitors: nothing like that can be attached to a
# cloud container, so they would only use memory.
for monitor in afc goa gphoto2 mtp udisks2; do
    rm -f "/usr/share/gvfs/remote-volume-monitors/$monitor.monitor"
done

# Firefox: updates come from APT, no first-run pages.
install -D -m 0644 "$D/defaults/firefox/policies.json" /etc/firefox/policies/policies.json

# Remember the image's own packages and APT sources; anything you add later is
# recorded by an APT hook and reinstalled automatically after a rebuild.
install -d "$D/baseline"
apt-mark showmanual | LC_ALL=C sort -u > "$D/baseline/apt-manual.txt"
find /etc/apt/sources.list.d -maxdepth 1 -type f | sort > "$D/baseline/sources.txt"
find /etc/apt/keyrings -maxdepth 1 -type f 2>/dev/null | sort > "$D/baseline/keyrings.txt"
printf 'DPkg::Post-Invoke { "if [ -x /opt/desktop/lib/record-packages ]; then /opt/desktop/lib/record-packages || true; fi"; };\n' \
    > /etc/apt/apt.conf.d/90-desktop-record-packages

python3 -m py_compile "$D/lib/desktopctl.py"
