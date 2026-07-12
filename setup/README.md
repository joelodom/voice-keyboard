# Pi setup — USB HID keyboard gadget

The voice keyboard works by making the Pi *be* a USB keyboard: a "USB gadget"
that exposes `/dev/hidg0` on the Pi and enumerates as a keyboard on the PC.
This directory contains everything to set that up:

- `create_keyboard_gadget.sh` — creates the gadget (run as root; idempotent)
- `vk-gadget.service` — optional systemd unit to recreate it at every boot

## Supported hardware

Gadget mode needs a Pi whose USB data port wires directly to the SoC:

| Model | Gadget mode | Data port |
|---|---|---|
| Pi Zero / Zero W / Zero 2 W | ✅ (Zero 2 W recommended) | the port labeled **USB** (not PWR) |
| Pi A+ / 3A+ | ✅ | the single USB-A port (needs A-to-A cable) |
| Pi 4 / CM4 | ✅ | the **USB-C power** port |
| Pi 5 | ✅ | the **USB-C power** port |
| Pi 3B / 3B+ / 2B / 1B | ❌ (USB goes through an onboard hub) | — |

Performance note: the small Vosk model runs comfortably on a Zero 2 W or
better. The original (single-core) Zero is too slow for live recognition.

On Pi 4/5 the same USB-C port carries both power (from the PC) and data; a
gaming PC's USB port powers a Pi 4 fine for this workload. The Zero 2 W can
also be powered entirely by the PC through its USB data port.

## 1. One-time boot configuration

Enable the `dwc2` USB device controller (Raspberry Pi OS Bookworm paths; on
older releases the files are `/boot/config.txt` and `/boot/cmdline.txt`):

```bash
grep -q '^dtoverlay=dwc2' /boot/firmware/config.txt || \
  echo "dtoverlay=dwc2" | sudo tee -a /boot/firmware/config.txt
grep -q 'modules-load=dwc2' /boot/firmware/cmdline.txt || \
  sudo sed -i 's/rootwait/rootwait modules-load=dwc2/' /boot/firmware/cmdline.txt
sudo reboot
```

## 2. Create the gadget

```bash
sudo ./create_keyboard_gadget.sh
ls -l /dev/hidg0        # should exist now
```

## 3. Recreate it at every boot (recommended)

```bash
sudo cp vk-gadget.service /etc/systemd/system/
sudo nano /etc/systemd/system/vk-gadget.service   # fix ExecStart path if needed
sudo systemctl daemon-reload
sudo systemctl enable --now vk-gadget.service
```

## 4. Verify end to end

Cable the Pi's **data port** to the PC, open a text editor on the PC, then:

```bash
sudo python3 ../voice-keyboard.py --test "grenade"
```

A `g` should appear in the editor (the default `grenade` binding taps G).

## Troubleshooting

- **`no USB device controller found in /sys/class/udc`** — the `dwc2`
  overlay isn't active. Re-check step 1 and reboot; confirm your Pi model
  supports gadget mode (table above).
- **`/dev/hidg0` exists but nothing types on the PC** — wrong port (Zero:
  you're in PWR, move to USB) or a power-only cable. Use a known data cable.
  `voice-keyboard.py` will also say "PC is not accepting keystrokes" if the
  host isn't polling the gadget.
- **`could not open /dev/hidg0 (Permission denied)`** — run with `sudo` (a
  udev rule for non-root operation is on the roadmap).
- **Remove the gadget without rebooting:**

  ```bash
  cd /sys/kernel/config/usb_gadget/voicekbd
  echo "" | sudo tee UDC
  sudo rm configs/c.1/hid.usb0
  sudo rmdir configs/c.1/strings/0x409 configs/c.1 functions/hid.usb0 strings/0x409
  cd .. && sudo rmdir voicekbd
  ```
