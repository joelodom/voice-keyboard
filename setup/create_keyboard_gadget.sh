#!/bin/bash
# create_keyboard_gadget.sh -- create the USB HID keyboard gadget that
# voice-keyboard.py writes to (/dev/hidg0). Run as root on the Pi.
#
# One-time prerequisites (details in setup/README.md):
#   * dtoverlay=dwc2 in /boot/firmware/config.txt
#   * modules-load=dwc2 after rootwait in /boot/firmware/cmdline.txt
#   * a gadget-capable Pi (Zero / Zero 2 W / A+ / 3A+ / 4 / 5) with its
#     USB DATA port -- not the power-only port -- cabled to the PC
#
# Idempotent: safe to run at every boot (see vk-gadget.service).
set -e

G=/sys/kernel/config/usb_gadget/voicekbd

modprobe libcomposite

if [ -d "$G" ]; then
    echo "voice-keyboard gadget already exists at $G"
    exit 0
fi

mkdir -p "$G"
cd "$G"

echo 0x1d6b > idVendor     # Linux Foundation
echo 0x0104 > idProduct    # Multifunction composite gadget
echo 0x0100 > bcdDevice
echo 0x0200 > bcdUSB

mkdir -p strings/0x409
echo "0000000000"     > strings/0x409/serialnumber
echo "voice-keyboard" > strings/0x409/manufacturer
echo "Voice Keyboard" > strings/0x409/product

mkdir -p configs/c.1/strings/0x409
echo "Config 1: HID keyboard" > configs/c.1/strings/0x409/configuration
echo 250 > configs/c.1/MaxPower

# Standard 63-byte USB boot keyboard report descriptor. Reports are the
# 8-byte [modifiers, reserved, key1..key6] frames voice-keyboard.py writes.
mkdir -p functions/hid.usb0
echo 1 > functions/hid.usb0/protocol       # keyboard
echo 1 > functions/hid.usb0/subclass       # boot interface subclass
echo 8 > functions/hid.usb0/report_length
printf '\x05\x01\x09\x06\xa1\x01\x05\x07\x19\xe0\x29\xe7\x15\x00\x25\x01\x75\x01\x95\x08\x81\x02\x95\x01\x75\x08\x81\x03\x95\x05\x75\x01\x05\x08\x19\x01\x29\x05\x91\x02\x95\x01\x75\x03\x91\x03\x95\x06\x75\x08\x15\x00\x25\x65\x05\x07\x19\x00\x29\x65\x81\x00\xc0' \
    > functions/hid.usb0/report_desc

ln -s functions/hid.usb0 configs/c.1/

UDC_NAME=$(ls /sys/class/udc 2>/dev/null | head -n 1)
if [ -z "$UDC_NAME" ]; then
    echo "ERROR: no USB device controller found in /sys/class/udc."       >&2
    echo "Check that dtoverlay=dwc2 is in /boot/firmware/config.txt and"  >&2
    echo "modules-load=dwc2 is in /boot/firmware/cmdline.txt, then"       >&2
    echo "reboot. (Pi 3B/3B+ cannot do gadget mode at all.)"              >&2
    exit 1
fi
echo "$UDC_NAME" > UDC

echo "OK: gadget bound to $UDC_NAME -- /dev/hidg0 should now exist."
