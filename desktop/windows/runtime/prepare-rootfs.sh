#!/usr/bin/env bash
# Runs inside the Ubuntu image as root in a private user/mount namespace.
set -euo pipefail

printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d
chmod 755 /usr/sbin/policy-rc.d
export DEBIAN_FRONTEND=noninteractive
apt-get -o APT::Sandbox::User=root update
apt-get -o APT::Sandbox::User=root -o Dpkg::Use-Pty=0 --yes --no-install-recommends install \
    ca-certificates curl dbus-x11 fonts-dejavu-core fonts-liberation \
    gir1.2-adw-1 gir1.2-gtk-4.0 gir1.2-webkit-6.0 \
    gsettings-desktop-schemas hicolor-icon-theme librsvg2-common libgl1 libgl1-mesa-dri \
    libegl-mesa0 mesa-vulkan-drivers python3-venv python3-cairo python3-gi \
    shared-mime-info xdg-utils
rm -f /usr/sbin/policy-rc.d
apt-get clean
rm -rf /var/lib/apt/lists/* /var/log/apt/*
useradd --uid 1000 --user-group --no-create-home --shell /bin/bash liquid
install -d -m 755 /home/liquid/.config
printf 'XDG_DOCUMENTS_DIR="$HOME/Documents"\n' > /home/liquid/.config/user-dirs.dirs
cat > /etc/wsl.conf <<'WSL'
[user]
default=liquid
WSL
