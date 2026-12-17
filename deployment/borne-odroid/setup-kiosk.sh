#!/usr/bin/env bash
# Transforme une borne prix (ODROID-C4 sous Armbian/Debian) en poste de scan inventaire.
# À lancer en root sur la borne :  sudo bash setup-kiosk.sh
#
# Variables modifiables (ex. : sudo URL=http://192.168.1.37/tc57/scan ROTATION=90 bash setup-kiosk.sh)
set -euo pipefail

URL="${URL:-https://inventaire.laboguin.com/dashboard}"   # appli complète (le scan marche depuis toutes les pages)
KIOSK_USER="${KIOSK_USER:-borne}"
ROTATION="${ROTATION:-normal}"   # normal | 90 | 180 | 270 (écran vertical → 90 ou 270)
KB_LAYOUT="${KB_LAYOUT:-fr}"     # clavier de la borne (AZERTY) ; le pont du lecteur suit la même disposition

[ "$(id -u)" -eq 0 ] || { echo "Lancer en root (sudo)"; exit 1; }

echo "==> Paquets"
apt-get update
# Sous Ubuntu, "chromium" est un paquet snap qui fonctionne mal en kiosque :
# on prend alors la version .deb du PPA xtradeb (disponible en arm64).
if grep -q '^ID=ubuntu' /etc/os-release; then
  CAND=$(apt-cache policy chromium 2>/dev/null | awk '/Candidate:/{print $2}')
  if [ -z "$CAND" ] || [ "$CAND" = "(none)" ] || echo "$CAND" | grep -qi snap; then
    echo "==> Ajout du PPA xtradeb pour Chromium en .deb"
    apt-get install -y software-properties-common
    add-apt-repository -y ppa:xtradeb/apps
    apt-get update
  fi
fi
apt-get install -y --no-install-recommends cage chromium wlr-randr seatd \
  fonts-dejavu-core evtest usbutils python3-evdev

echo "==> Pont lecteur série → clavier (si le lecteur est en /dev/ttyACM*)"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/scanner-bridge.py" ]; then
  install -m 755 "$SCRIPT_DIR/scanner-bridge.py" /usr/local/bin/borne-scanner-bridge
  echo uinput > /etc/modules-load.d/uinput.conf
  modprobe uinput || true
  # ModemManager sonde les /dev/ttyACM* avec des commandes AT au démarrage :
  # ça perturbe les lecteurs Datalogic en USB-COM. On l'écarte.
  echo 'ATTRS{idVendor}=="05f9", ENV{ID_MM_DEVICE_IGNORE}="1"' > /etc/udev/rules.d/99-datalogic-no-modemmanager.rules
  systemctl disable --now ModemManager.service 2>/dev/null || true
  systemctl mask ModemManager.service 2>/dev/null || true
  cat > /etc/systemd/system/borne-scanner.service <<EOF
[Unit]
Description=Pont lecteur de codes-barres série vers clavier virtuel
After=systemd-udev-settle.service
Before=borne-kiosk.service

[Service]
Environment=SCANNER_LAYOUT=$KB_LAYOUT
ExecStart=/usr/bin/python3 /usr/local/bin/borne-scanner-bridge
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now borne-scanner.service
else
  echo "   scanner-bridge.py absent à côté du script : pont non installé"
fi

echo "==> Utilisateur kiosque '$KIOSK_USER'"
id "$KIOSK_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$KIOSK_USER"
usermod -aG video,input,render,audio "$KIOSK_USER" 2>/dev/null || true
systemctl enable --now seatd

echo "==> Script de lancement"
cat > /usr/local/bin/borne-kiosk <<EOF
#!/bin/sh
# Rotation de l'écran puis Chromium plein écran ; relancé automatiquement s'il plante.
if [ "$ROTATION" != "normal" ]; then
  OUT=\$(wlr-randr | awk 'NR==1{print \$1}')
  wlr-randr --output "\$OUT" --transform $ROTATION || true
fi
while true; do
  chromium --kiosk --noerrdialogs --disable-infobars --no-first-run \\
    --disable-translate --disable-features=TranslateUI,Translate \\
    --disable-session-crashed-bubble --overscroll-history-navigation=0 \\
    --disable-pinch --check-for-update-interval=31536000 \\
    --ozone-platform=wayland --password-store=basic \\
    "$URL"
  sleep 3
done
EOF
chmod +x /usr/local/bin/borne-kiosk

echo "==> Service systemd (démarre au boot sur tty1)"
cat > /etc/systemd/system/borne-kiosk.service <<EOF
[Unit]
Description=Borne inventaire (cage + chromium)
After=network-online.target seatd.service systemd-user-sessions.service
Wants=network-online.target
Conflicts=getty@tty1.service

[Service]
User=$KIOSK_USER
PAMName=login
TTYPath=/dev/tty1
StandardInput=tty
Environment=XKB_DEFAULT_LAYOUT=$KB_LAYOUT
Environment=WLR_LIBINPUT_NO_DEVICES=1
ExecStart=/usr/bin/cage -d -s -- /usr/local/bin/borne-kiosk
Restart=always
RestartSec=5

[Install]
WantedBy=graphical.target
EOF

systemctl disable getty@tty1.service 2>/dev/null || true
systemctl set-default graphical.target
systemctl daemon-reload
systemctl enable borne-kiosk.service

echo "==> Rotation du tactile (wch Touch 1a86:e2e4) alignée sur l'écran"
case "$ROTATION" in
  90)  MATRICE="0 -1 1 1 0 0" ;;   # validé sur la borne Z23100425
  180) MATRICE="-1 0 1 0 -1 1" ;;
  270) MATRICE="0 1 0 -1 0 1" ;;
  *)   MATRICE="" ;;
esac
if [ -n "$MATRICE" ]; then
  echo "ACTION==\"add|change\", KERNEL==\"event*\", ATTRS{idVendor}==\"1a86\", ATTRS{idProduct}==\"e2e4\", ENV{LIBINPUT_CALIBRATION_MATRIX}=\"$MATRICE\"" \
    > /etc/udev/rules.d/99-borne-tactile.rules
else
  rm -f /etc/udev/rules.d/99-borne-tactile.rules
fi
udevadm control --reload && udevadm trigger || true

echo "==> Pas de mise en veille de l'écran"
sed -i 's/^#\?HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf || true
grep -q consoleblank /boot/armbianEnv.txt 2>/dev/null || \
  sed -i 's/^extraargs=\(.*\)/extraargs=\1 consoleblank=0/' /boot/armbianEnv.txt 2>/dev/null || true

echo
echo "Terminé. Redémarrer :  sudo reboot"
echo "Page affichée : $URL"
