"""
Wireless (Wi-Fi) connection to the phone - no USB cable during play.

  python wireless.py                       auto: saved address -> USB phone -> mDNS discovery -> guided pairing
  python wireless.py pair IP:PORT CODE     pair once (Android 11+: Wireless debugging > Pair device with pairing code)
  python wireless.py connect IP:PORT       connect to the port shown on the Wireless debugging screen
  python wireless.py usb                   switch back to USB mode

Phone and laptop must be on the same Wi-Fi / hotspot. The chosen address is saved in device.json and
exported as ANDROID_SERIAL, which both adb and scrcpy honour (so it also works with a cable plugged in).
"""
import json
import os
import re
import sys
import time

import screen

HERE = os.path.dirname(os.path.abspath(__file__))
SAVE = os.path.join(HERE, "device.json")


def devices():
    """-> {serial: state}"""
    out = {}
    for line in screen.adb("devices").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    return out


def is_wifi(serial):
    return ":" in serial or "._adb-tls-connect." in serial


def saved():
    try:
        return json.load(open(SAVE)).get("serial")
    except Exception:
        return None


def save(serial):
    json.dump({"serial": serial}, open(SAVE, "w"))


def connect(addr):
    out = screen.adb("connect", addr, timeout=15)
    ok = "connected" in out and "fail" not in out.lower() and "cannot" not in out.lower()
    if ok:
        time.sleep(0.5)
        ok = devices().get(addr) == "device"
    return ok, out


def phone_ip(serial):
    out = screen.adb("-s", serial, "shell", "ip", "-f", "inet", "addr", "show", "wlan0")
    m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
    return m.group(1) if m else None


def from_usb():
    """Cable plugged in now: switch the phone's adb to TCP/IP port 5555 and connect over Wi-Fi."""
    usb = [s for s, st in devices().items() if st == "device" and not is_wifi(s)]
    if not usb:
        return None
    ip = phone_ip(usb[0])
    if not ip:
        print("  phone is not on Wi-Fi (no wlan0 address)")
        return None
    print(f"  USB phone found, Wi-Fi IP {ip}: switching adb to Wi-Fi (port 5555) ...")
    screen.adb("-s", usb[0], "tcpip", "5555")
    time.sleep(2.5)
    for _ in range(5):
        ok, out = connect(f"{ip}:5555")
        if ok:
            return f"{ip}:5555"
        time.sleep(1)
    print("  could not connect:", out)
    return None


def from_mdns():
    """Android 11+ Wireless debugging advertises itself on the network once paired."""
    out = screen.adb("mdns", "services", timeout=10)
    for line in out.splitlines():
        if "_adb-tls-connect" in line:
            m = re.search(r"(\d+\.\d+\.\d+\.\d+:\d+)", line)
            if m:
                ok, _ = connect(m.group(1))
                if ok:
                    return m.group(1)
    return None


def pair(addr, code):
    out = screen.adb("pair", addr, code, timeout=30)
    print(" ", out)
    return "Successfully paired" in out


def ensure(interactive=True):
    """Return a connected Wi-Fi serial (and export it), or None."""
    devs = devices()
    s = saved()
    if s:
        if devs.get(s) == "device":
            return use(s)
        print(f"  reconnecting to {s} ...")
        ok, _ = connect(s)
        if ok:
            return use(s)
    live = [x for x, st in devs.items() if st == "device" and is_wifi(x)]
    if live:
        return use(live[0])
    for how, fn in (("USB cable", from_usb), ("network discovery", from_mdns)):
        print(f"  trying {how} ...")
        s = fn()
        if s:
            return use(s)
    if not interactive:
        return None
    print("""
  Not connected yet. On the phone (same Wi-Fi as this laptop):
    Settings > Developer options > Wireless debugging > ON
    tap 'Pair device with pairing code'  - it shows  IP:port  and a 6-digit code""")
    addr = input("  Pairing IP:port  > ").strip()
    code = input("  6-digit code     > ").strip()
    if not pair(addr, code):
        return None
    time.sleep(2)
    s = from_mdns()
    if not s:
        conn = input("  Now type the IP:port shown on the Wireless debugging screen (not the pairing one) > ").strip()
        ok, out = connect(conn)
        s = conn if ok else None
        if not ok:
            print(" ", out)
    return use(s) if s else None


def use(serial):
    save(serial)
    os.environ["ANDROID_SERIAL"] = serial
    print(f"  WIRELESS: using {serial}")
    return serial


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["pair"] and len(a) == 3:
        sys.exit(0 if pair(a[1], a[2]) else 1)
    if a[:1] == ["connect"] and len(a) == 2:
        ok, out = connect(a[1])
        print(" ", out)
        if ok:
            use(a[1])
        sys.exit(0 if ok else 1)
    if a[:1] == ["usb"]:
        print(screen.adb("usb"))
        try:
            os.remove(SAVE)
        except OSError:
            pass
        sys.exit(0)
    sys.exit(0 if ensure() else 1)
