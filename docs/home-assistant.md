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
bash scripts/start-haos.sh
```

`start-haos.sh` uses KVM, UEFI, virtio storage/network, and local QMP/serial consoles. It starts a transient user service. `python3 scripts/install-autostart.py` installs a user-login startup unit that runs this idempotent script. The VM starts when you sign in to Linux Mint; this is not a before-login system service.

Check:

```bash
systemctl --user status home-assistant-vm
journalctl --user -u home-assistant-vm --no-pager -n 30
tail -n 30 data/haos/serial.log
```

First boot installs Home Assistant and can take several minutes. When ready, open <http://homeassistant.local:8123/> on your home network. Create the owner account directly in the page, then use the iPhone Companion app to share the existing Apple Home Matter bulbs.

## Stop and recovery

Use Home Assistant's shutdown action for a clean guest shutdown. `python3 scripts/vm-powerdown.py` requests ACPI shutdown, but the guest may ignore it; verify the VM actually exited. Its local `data/haos/console.sock` is available for OS diagnostics and a guest `poweroff` when necessary. Avoid force-killing QEMU while the disk is in use.

Before a future snapshot or backup, shut the VM down cleanly or use a supported live-backup method. The downloaded archive is not a backup of your paired devices and settings.

To undo the network bridge, first shut down the VM, remove `data/network/confirmed`, and run `bash data/network/rollback.sh`. Then remove only the three `home-dashboard-*` NetworkManager profiles. The original `enp4s0` profile is preserved.

Reference: [Home Assistant on Linux](https://www.home-assistant.io/installation/linux/), [Matter setup](https://www.home-assistant.io/integrations/matter/).
