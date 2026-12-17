# Ubuntu desktop in GitHub Codespaces

A full Ubuntu 26.04 LTS desktop (XFCE) that runs **directly in the Codespace container** and is reached
with Remote Desktop. It replaces the Windows virtual machine set-up, which is still available on the
`main` branch.

| | Windows VM (`main`) | Ubuntu desktop (this branch) |
|---|---|---|
| How it runs | Windows inside QEMU, inside Docker, inside the Codespace | Linux directly in the container, no virtual machine |
| Memory for your apps | about 12.3 GB for the whole VM, Windows itself included | all of it, minus a 2.3 GB safety margin |
| Free space shown | a 128 GB virtual disk on a ~32 GB real disk | the real disk, to the byte |
| Space used by the system | ~13 GB right after installing Windows, then growing | 3.5 GB image; caches on the scratch disk |
| Unexpected stops | no explanation | each stop recorded and explained |

> [!CAUTION]
> For development and testing. GitHub's Codespaces terms allow use for developing the project in the
> repository; misuse can cost you Codespaces access. Codespaces are deleted 30 days after their last use
> by default, so back up anything important.

## Start

1. Create a Codespace from **this branch** (Code → Codespaces → ⋯ → *New with options*). The
   devcontainer asks for the 4-core / 16 GB machine for the best performance.
2. Wait until the terminal shows **Ubuntu desktop is running** (the first build takes a few minutes).
3. Connect with Remote Desktop, either way:
   - **GitHub CLI tunnel** (nothing else to install): on your computer run
     `gh codespace ports forward 3389:13389 --codespace YOUR_CODESPACE_NAME`, keep it running and connect
     your Remote Desktop app to `localhost:13389`.
   - **Tailscale** (usually lower latency): run `start-tailscale` in the Codespace terminal once, log in,
     then connect to the address it prints. The login is remembered.
4. Log in with the username and password from `cat /workspaces/.desktop/credentials.txt`
   (change the password with `desktop password`).
5. **Keep the Codespace's browser tab (or VS Code) open** while you use the desktop. See
   [the idle timeout](#idle-timeout-keep-the-codespace-tab-open).

Remote Desktop apps: Windows *Remote Desktop Connection*, macOS *Windows App*, Linux Remmina or
`xfreerdp3 /gfx`. Disconnecting keeps your session: reconnecting brings back your open apps.

### If XFCE reports “Unable to load a failsafe session”

If Remote Desktop accepts your login and shows this message, click **Quit**.
In the Codespace terminal, run `desktop start` and sign in again. This checks
the home folder without resetting the password. A new desktop session also
repairs root-owned home and configuration folders before XFCE starts.

## What's included

Firefox (Mozilla's own .deb, not a snap), LibreOffice Writer, Calc and Impress, Thunar file manager
with archive support, Mousepad text editor, Atril PDF viewer, Ristretto image viewer, mpv, calculator,
task manager, screenshots, terminal, Git and the GitHub CLI. Sound and clipboard work over Remote Desktop.
Fonts include Arabic, emoji and Microsoft-compatible metrics.

Install more:

- `sudo apt install PACKAGE`: packages you add are recorded and **reinstalled automatically after a
  rebuild**.
- Flatpak apps from Flathub: `flatpak install --user flathub APP` (stored in your home folder, so they
  persist).

## The status panel

The right side of the taskbar always shows, refreshed every 10 seconds:

`⏱ 11h 42m left   💾 17.6 GB free   🧠 10.9 GB free`

- **Time left** until GitHub's 12-hour maximum lifetime stops the Codespace. Orange under 1 hour, red
  under 15 minutes, with notifications at 30, 10 and 3 minutes.
- **Disk free**: the real free space of your persistent disk. Orange under 3 GB, red under 1 GB.
- **Memory free**: available memory. Orange when it nears the memory guard.

Hover for details (stop time, idle timeout, scratch disk), click for the full report (`desktop status`).

## Shutdowns: what can stop the Codespace, and how you know

Every stop is recorded. After the Codespace starts again, `desktop why-stopped` (also shown in the
terminal and by `desktop status`) tells you which cause it was and the evidence. `desktop why-stopped --all`
shows the history.

| Cause | Warning beforehand | What happens |
|---|---|---|
| **12-hour maximum lifetime** (GitHub stops every codespace after 12 hours, even in use) | countdown in the panel; notifications at 30, 10, 3 min | Codespace stops; start it again to continue |
| **Idle timeout** (no activity *in the Codespace tab* for your timeout, default 30 min) | notification if you use the desktop while the tab isn't reporting your activity | Codespace stops |
| **Memory almost full** | notification when memory gets low | the memory guard closes the app using the most memory; the Codespace keeps running |
| **Disk almost full** | notifications at 3 GB and 1 GB free | apps may fail to save |
| **Rebuild**, a stop from github.com or another device, your usage limit, GitHub maintenance | – | explained as such afterwards |

If the machine stops without any stop signal, the report says so and shows the memory, disk and activity
at the last check (every 15 seconds), so even a GitHub-side failure is identified as one.

### Idle timeout: keep the Codespace tab open

GitHub's idle timer counts activity in the Codespace's VS Code tab and terminals, not Remote Desktop
traffic. So with only Remote Desktop open, the Codespace stops after your idle timeout even while you
work. To prevent that, a VS Code task named **Desktop activity** starts automatically when the Codespace
tab opens. It prints one line a minute **only while you are actually using the desktop**. When you stop
using the desktop it prints nothing, and the idle timeout works normally. The panel's tooltip and
`desktop status` show whether GitHub can see your desktop use.

Set your idle timeout at <https://github.com/settings/codespaces>. Put the same number in
`CODESPACE_IDLE_TIMEOUT_MINUTES` (see [Settings](#settings)) for more precise explanations.

### Memory guard

When available memory drops below the safety margin (15% of memory, at least 2 GB), the desktop app
using the most memory is closed, a notification says which one, and the event is logged. Root processes
(VS Code server, the Codespaces agent) and the desktop's own core (display, panel, window manager,
Remote Desktop) are never closed. This keeps the Codespace alive instead of the machine killing it.

## Storage

| Where | What | Survives a stop | Survives a rebuild |
|---|---|---|---|
| `/workspaces/.desktop/home` = `/home/ubuntu` | your files, settings, Firefox profile, Flatpak apps | yes | yes |
| `/workspaces/.desktop` (rest) | password, Remote Desktop certificate, Tailscale login, logs | yes | yes |
| System disk | apt packages | yes | reinstalled automatically |
| `/tmp` scratch disk (*Scratch* bookmark in the file manager) | app caches, big temporary files | **no** (erased) | – |

- Numbers are real: there is no virtual disk image, so free space can't "fill up while looking empty".
- Caches (browser cache, thumbnails) live on the scratch disk, so your persistent storage only grows
  when you save something. Logs are size-limited.
- `desktop status --fresh` shows what uses the space: home folder, Trash, Flatpak apps, repository.
- **File transfer**: in VS Code's Explorer, the `desktop-home` folder is your desktop home folder.
  Drag files in to upload; right-click → *Download* to download. Or use Firefox.

## Commands

| Command | Does |
|---|---|
| `desktop status [--fresh]` | time left, idle-timeout visibility, real storage and memory, last stop |
| `desktop why-stopped [--all]` | why the last session(s) ended |
| `desktop connect` | connection instructions |
| `desktop password` | change the Remote Desktop password (kept across rebuilds) |
| `desktop restart` / `desktop stop` / `desktop start` | restart / stop / start the desktop services |
| `desktop doctor` | diagnostics: services, port, logs |
| `start-tailscale` | connect to your Tailscale network |

## Settings

`/workspaces/.desktop/settings.env` (edit with `sudo mousepad /workspaces/.desktop/settings.env`, then
`sudo desktop restart`):

| Setting | Default | Meaning |
|---|---|---|
| `TIMEZONE` | `TZ` from devcontainer.json (`Asia/Amman`) | clock time zone |
| `CODESPACE_IDLE_TIMEOUT_MINUTES` | unknown | your idle timeout, for precise warnings and explanations |
| `MEMORY_GUARD` | `on` | `off` disables the memory guard |
| `MEMORY_GUARD_MIN_AVAILABLE_MB` | 15% of memory, at least 2048 | the memory safety margin |

## Performance

- Use the 4-core / 16 GB machine (default here) and a region close to you.
- Remote Desktop uses the RemoteFX graphics pipeline (xrdp 0.10). In Windows' *Remote Desktop
  Connection*, set *Experience → LAN* for the smoothest picture.
- Tailscale connects directly (peer-to-peer) when possible; `tailscale ping YOUR_COMPUTER` shows whether it does.
- There is no GPU: video and 3D are rendered by the CPU. Window effects are off to save CPU and bandwidth.
- An idle desktop with Firefox and LibreOffice open uses under 1% CPU.

## Limits you should know

- GitHub's free plan includes 120 core hours (30 hours on the 4-core machine, 60 on 2-core) and
  15 GB-month of storage per month. For more hours, set `hostRequirements` in
  `.devcontainer/devcontainer.json` to 2 cpus / 8gb.
- Remote Desktop drive redirection isn't available (Ubuntu builds xrdp without it); use the
  `desktop-home` folder in VS Code or Firefox to move files.
- The first login to Firefox and LibreOffice shows their own welcome screens once.

## Testing

- `python3 tests/test_desktopctl.py`: unit tests for the stop explanations, panel and storage logic.
- `sudo tests/codespace-sim.sh create|stop|kill|start|rebuild|destroy`: runs the image locally the way
  Codespaces does (separate persistent and scratch disks, the same lifecycle commands) to test stops,
  restarts and rebuilds.
