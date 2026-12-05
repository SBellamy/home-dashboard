#!/usr/bin/env bash
# Local Linux Mint setup. Retains the existing Ethernet profile for rollback.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/network
if [[ -e data/network/confirmed ]]; then
  nmcli -f GENERAL.STATE,IP4.ADDRESS device show br-home
  exit 0
fi
[[ $(nmcli -g GENERAL.STATE device show wlp1s0) == 100* ]] || { echo 'Keep Wi-Fi connected during bridge setup.'; exit 1; }
[[ $(nmcli -g GENERAL.CONNECTION device show enp4s0) == enp4s0 ]] || { echo 'Unexpected Ethernet profile; inspect before continuing.'; exit 1; }
nmcli connection show enp4s0 > data/network/original-ethernet.txt
cat > data/network/rollback.sh <<'ROLLBACK'
#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
[[ -e confirmed ]] && exit 0
for profile in home-dashboard-ethernet home-dashboard-tap home-dashboard-bridge; do
  if nmcli -g NAME connection show --active | grep -Fxq "$profile"; then
    nmcli connection down "$profile" || true
  fi
done
if [[ $(nmcli -g GENERAL.CONNECTION device show enp4s0) != enp4s0 ]]; then
  nmcli connection up enp4s0
fi
ROLLBACK
chmod 700 data/network/rollback.sh
rollback() { bash data/network/rollback.sh; }
trap rollback ERR
for name in home-dashboard-tap home-dashboard-ethernet home-dashboard-bridge; do
  if nmcli -g NAME connection show | grep -Fxq "$name"; then
    echo "Existing $name profile needs inspection before setup."
    exit 1
  fi
done
mac=$(nmcli --escape no -g GENERAL.HWADDR device show enp4s0)
nmcli connection add type bridge con-name home-dashboard-bridge ifname br-home \
  bridge.stp no bridge.mac-address "$mac" ipv4.method auto ipv4.route-metric 100 \
  ipv6.method auto ipv6.route-metric 100 connection.autoconnect no
nmcli connection add type ethernet con-name home-dashboard-ethernet ifname enp4s0 \
  master br-home slave-type bridge connection.autoconnect no connection.autoconnect-priority 100
nmcli connection add type tun con-name home-dashboard-tap ifname tap-ha mode tap owner "$(id -u)" \
  vnet-hdr yes master br-home slave-type bridge connection.autoconnect no
# A separate timer restores Ethernet if this setup process is interrupted.
systemd-run --user --unit=home-dashboard-network-rollback --on-active=90s \
  /usr/bin/bash "$PWD/data/network/rollback.sh"
nmcli --wait 5 connection up home-dashboard-bridge || true
nmcli --wait 25 connection up home-dashboard-ethernet
nmcli --wait 10 connection up home-dashboard-tap
for attempt in {1..20}; do
  if nmcli -g IP4.ADDRESS device show br-home | grep -q '^10\.0\.0\.'; then break; fi
  sleep 1
done
nmcli -g IP4.ADDRESS device show br-home | grep -q '^10\.0\.0\.'
curl --interface br-home --connect-timeout 5 --max-time 8 --fail --silent --output /dev/null http://10.0.0.1/
nmcli connection modify home-dashboard-bridge connection.autoconnect yes connection.autoconnect-slaves 1
nmcli connection modify home-dashboard-ethernet connection.autoconnect yes
nmcli connection modify home-dashboard-tap connection.autoconnect yes
touch data/network/confirmed
systemctl --user stop home-dashboard-network-rollback.timer
trap - ERR
echo 'Bridge ready. Original enp4s0 profile retained.'
nmcli -f GENERAL.STATE,IP4.ADDRESS device show br-home
