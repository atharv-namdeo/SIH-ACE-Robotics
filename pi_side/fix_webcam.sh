#!/bin/bash
# Retries a USB unbind/bind cycle for a USB webcam if it enumerated but the
# uvcvideo driver failed its initial probe (a transient -71/EPROTO race that
# can happen at boot). Adjust DEVICE_PATH below to match your webcam's USB
# port (check with: ls /sys/bus/usb/devices/ after lsusb identifies it).
DEVICE_PATH="3-1"

for i in 1 2 3 4 5; do
    if [ -e /dev/video0 ]; then
        echo "video0 present, ok"
        exit 0
    fi
    if [ -e /sys/bus/usb/devices/$DEVICE_PATH ]; then
        echo "$DEVICE_PATH" > /sys/bus/usb/drivers/usb/unbind 2>/dev/null
        sleep 1
        echo "$DEVICE_PATH" > /sys/bus/usb/drivers/usb/bind 2>/dev/null
    fi
    sleep 2
done
if [ -e /dev/video0 ]; then
    echo "video0 recovered after retries"
else
    echo "video0 still missing after retries"
fi
