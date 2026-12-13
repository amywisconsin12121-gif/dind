This folder keeps the Ubuntu desktop's data. It survives Codespace stops and
rebuilds (it is deleted only when the Codespace itself is deleted).

  home/             your home folder (/home/ubuntu in the desktop)
  credentials.txt   Remote Desktop username and password (readable by root only)
  settings.env      optional settings (time zone, idle timeout, memory guard)
  state/            time left, last heartbeat, explanation of the last stop
  logs/             session history and events (size-limited)
  packages/         apt packages you installed, reinstalled after a rebuild
  secrets/          password hash, Remote Desktop certificate, Tailscale login

Commands: desktop status | desktop why-stopped | desktop connect | desktop doctor
