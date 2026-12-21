# Home Assistant VM

The plan is Home Assistant OS on KVM, with 2 vCPUs and 3 GB RAM. The Mini keeps Linux Mint and Docker. Home Assistant runs separately from the dashboard.

This follows the supported Home Assistant OS route for Matter. A standalone Docker Matter server is possible but isn't the recommended supported installation.

## Host packages

```bash
sudo apt-get update
sudo apt-get install qemu-kvm libvirt-daemon-system libvirt-clients virtinst ovmf
sudo usermod -aG kvm,libvirt tom
```

An existing login may need signing out and back in for group membership. Check `/dev/kvm` access before launching a VM. The setup scripts use a user-owned QEMU process, not root inside a container.

## Disk

```bash
python3 scripts/fetch-haos.py
```

Downloads HAOS 18.4 from the official GitHub release linked by Home Assistant's Linux installation guide, verifies the SHA-256 from GitHub's release metadata, then extracts the disk into ignored `data/haos/`. It never overwrites an existing VM disk.

## Network

The VM needs normal access to the home LAN with IPv6 and multicast. A default NAT-only VM network is not the intended setup.

`scripts/prepare-network.sh` is specific to this Mini: Ethernet `enp4s0`, backup Wi-Fi `wlp1s0`, gateway `10.0.0.1`. Review before running elsewhere. It creates a bridge `br-home` and a user-owned TAP `tap-ha` using NetworkManager. The original Ethernet profile is retained. A 90-second user timer rolls back the switch unless the bridge obtains a LAN address and reaches the gateway. No router settings change.

```bash
bash scripts/prepare-network.sh
python3 scripts/install-autostart.py   # then run the root steps it prints
bash scripts/start-haos.sh
```

`install-autostart.py` installs two user units:

- `home-assistant-vm.service` runs `scripts/run-haos-vm.sh` (KVM, UEFI, virtio storage/network, local QMP/serial consoles). It restarts on failure and keeps retrying at boot until `tap-ha` exists. Stopping it runs `vm-powerdown.py --wait`, which asks the HA Supervisor to shut the OS down and waits for QEMU to exit. HAOS ignores the ACPI power button, so a plain SIGTERM would hard-stop the guest.
- `home-assistant-backup-pull.timer` copies HA's backups to `~/Backups/home-assistant` daily at 05:15 (`scripts/pull-ha-backups.py`, keeps 14).

It also prints two one-time root steps. `loginctl enable-linger` starts the VM at boot without a login. The `user@UID.service.d/zz-homeassistant-vm.conf` drop-in orders the user session to stop before NetworkManager and Avahi at shutdown, and raises Ubuntu's 5 s user-session stop timeout to 150 s, so a Mini shutdown waits for the guest. Keep the `zz-` prefix: it must sort after Ubuntu's `timeout.conf`. Set `HA_URL` in `.env` to HA's reserved IP (here `http://10.0.0.209`). The reboot test on 2026-12-21 showed that `homeassistant.local` can stop resolving partway through a shutdown, and then the clean stop falls back to the ACPI button, which HAOS ignores.

Check:

```bash
systemctl --user status home-assistant-vm
journalctl --user -u home-assistant-vm --no-pager -n 30
tail -n 30 data/haos/serial.log
```

First boot installs Home Assistant and can take several minutes. When ready, open <http://homeassistant.local/> (HA serves on port 80 here) on your home network. Create the owner account directly in the page, then use the iPhone Companion app to share the existing Apple Home Matter bulbs.

## Stop and recovery

`systemctl --user stop home-assistant-vm` shuts the guest down cleanly (see above), and so does a normal Mini shutdown. `python3 scripts/vm-powerdown.py` does the same without systemd. Its local `data/haos/console.sock` is available for OS diagnostics. Avoid force-killing QEMU while the disk is in use.

HA makes an automatic backup daily at 04:30 and keeps 7 inside the VM. Copies on the Mini are in `~/Backups/home-assistant`. They include the Matter Server add-on, so the bulb pairings are restored along with HA. They are unencrypted, so keep that folder private.

Before a future snapshot or backup, shut the VM down cleanly or use a supported live-backup method. The downloaded archive is not a backup of your paired devices and settings.

To undo the network bridge, first shut down the VM, remove `data/network/confirmed`, and run `bash data/network/rollback.sh`. Then remove only the three `home-dashboard-*` NetworkManager profiles. The original `enp4s0` profile is preserved, but its autoconnect was turned off on 2026-12-21 so it can't take the NIC out of the bridge at boot. Turn it back on after a rollback: `sudo nmcli con mod enp4s0 connection.autoconnect yes`.

The Mini is on 10.0.0.0/24 twice (br-home and Wi-Fi). `/etc/sysctl.d/90-home-dashboard-arp.conf` sets `arp_ignore=1` and `arp_announce=2`, so neighbours learn the right MAC for each address.

Reference: [Home Assistant on Linux](https://www.home-assistant.io/installation/linux/), [Matter setup](https://www.home-assistant.io/integrations/matter/).
