# syntax=docker/dockerfile:1
# Full Ubuntu 26.04 LTS desktop (XFCE) for GitHub Codespaces, reached with
# Remote Desktop through xrdp 0.10. Linux runs directly in the container:
# no virtual machine, no virtual disk image, no nested virtualization.
ARG BASE_IMAGE=ubuntu:26.04
FROM ${BASE_IMAGE}

ARG DEBIAN_FRONTEND=noninteractive
ENV LANG=en_US.UTF-8 \
    LANGUAGE=en_US:en

# snapd cannot run inside a container, and Ubuntu's "firefox" and "chromium"
# packages are only snap wrappers. Block snapd so nothing pulls it in.
COPY apt/preferences.d/ /etc/apt/preferences.d/

# The optional proxy_ca secret is only for builds behind an HTTPS-inspecting
# proxy. Codespaces builds do not need it and nothing from it stays in the image.
RUN --mount=type=secret,id=proxy_ca \
    set -eu; \
    if [ -s /run/secrets/proxy_ca ]; then \
      install -m 0644 /run/secrets/proxy_ca /tmp/build-ca.crt; \
      printf 'Acquire::https::CaInfo "/tmp/build-ca.crt";\n' > /etc/apt/apt.conf.d/99-build-ca; \
    fi; \
    apt-get update; \
    apt-get install --yes --no-install-recommends \
      ca-certificates curl wget gnupg sudo locales tzdata dbus dbus-x11 \
      procps psmisc iproute2 iputils-ping less nano vim-tiny git openssh-client \
      unzip zip p7zip-full xz-utils bzip2 file htop jq python3 bash-completion \
      acl openssl util-linux xdg-utils xdg-user-dirs libnotify-bin xprintidle \
      earlyoom fuse3 libfuse2t64 gh \
      xrdp xorgxrdp \
      xfce4 xfce4-terminal xfce4-whiskermenu-plugin xfce4-genmon-plugin \
      xfce4-pulseaudio-plugin xfce4-notifyd xfce4-taskmanager \
      xfce4-screenshooter thunar-archive-plugin tumbler gvfs gvfs-backends \
      mousepad ristretto atril xarchiver galculator mpv \
      greybird-gtk-theme elementary-xfce-icon-theme adwaita-icon-theme \
      fonts-noto-core fonts-noto-ui-core fonts-noto-color-emoji fonts-dejavu-core \
      fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea \
      at-spi2-core \
      pipewire pipewire-pulse wireplumber pipewire-module-xrdp pulseaudio-utils \
      pavucontrol \
      libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-gtk3 \
      flatpak; \
    sed -i 's/^# *en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' /etc/locale.gen; \
    locale-gen; \
    update-locale LANG=en_US.UTF-8; \
    rm -f /etc/apt/apt.conf.d/99-build-ca /tmp/build-ca.crt; \
    rm -rf /var/lib/apt/lists/*

# Firefox as a normal .deb from Mozilla's own APT repository (verified key).
RUN --mount=type=secret,id=proxy_ca \
    set -eu; \
    ca=/etc/ssl/certs/ca-certificates.crt; \
    if [ -s /run/secrets/proxy_ca ]; then \
      ca=/tmp/build-ca.crt; \
      install -m 0644 /run/secrets/proxy_ca "$ca"; \
      printf 'Acquire::https::CaInfo "/tmp/build-ca.crt";\n' > /etc/apt/apt.conf.d/99-build-ca; \
    fi; \
    install -d -m 0755 /etc/apt/keyrings; \
    curl --fail --location --retry 3 --cacert "$ca" \
      https://packages.mozilla.org/apt/repo-signing-key.gpg \
      --output /etc/apt/keyrings/packages.mozilla.org.asc; \
    fingerprint=$(gpg --show-keys --with-colons /etc/apt/keyrings/packages.mozilla.org.asc | awk -F: '/^fpr:/{print $10; exit}'); \
    [ "$fingerprint" = 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 ]; \
    printf 'deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main\n' \
      > /etc/apt/sources.list.d/mozilla.list; \
    apt-get update; \
    apt-get install --yes --no-install-recommends firefox; \
    test -x /usr/lib/firefox/firefox; \
    rm -f /etc/apt/apt.conf.d/99-build-ca /tmp/build-ca.crt; \
    rm -rf /var/lib/apt/lists/*

# Tailscale (optional, for lower-latency Remote Desktop). Checksum verified.
ARG TAILSCALE_VERSION=1.106.5
RUN --mount=type=secret,id=proxy_ca \
    set -eu; \
    ca=/etc/ssl/certs/ca-certificates.crt; \
    if [ -s /run/secrets/proxy_ca ]; then ca=/run/secrets/proxy_ca; fi; \
    cd /tmp; \
    base="https://pkgs.tailscale.com/stable/tailscale_${TAILSCALE_VERSION}_amd64.tgz"; \
    curl --fail --location --retry 3 --cacert "$ca" "$base" --output tailscale.tgz; \
    curl --fail --location --retry 3 --cacert "$ca" "$base.sha256" --output tailscale.sha256; \
    printf '%s  tailscale.tgz\n' "$(cut -d ' ' -f 1 tailscale.sha256)" | sha256sum --check -; \
    tar -xzf tailscale.tgz; \
    install -m 0755 "tailscale_${TAILSCALE_VERSION}_amd64/tailscale" /usr/local/bin/tailscale; \
    install -m 0755 "tailscale_${TAILSCALE_VERSION}_amd64/tailscaled" /usr/local/bin/tailscaled; \
    rm -rf tailscale.tgz tailscale.sha256 "tailscale_${TAILSCALE_VERSION}_amd64"

# Desktop tools, configuration and defaults. Kept last so that editing them
# does not repeat the package downloads above.
COPY desktop/ /opt/desktop/
RUN bash /opt/desktop/build/configure-image.sh

# The container's main process: starts the desktop services and records how
# and when the container stops, so every stop can be explained afterwards.
CMD ["/opt/desktop/bin/desktop-init"]
