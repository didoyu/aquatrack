#!/usr/bin/python3
"""Local Raspberry Pi desktop/console only. No HTTP listener or stored app passwords."""
import getpass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import os
import subprocess
import sys
import time
import uuid

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"


def valid(name, password):
    return (1 <= len(name.encode()) <= 32 and name.isprintable()
            and 8 <= len(password.encode()) <= 63 and password.isascii() and password.isprintable())


def private(address):
    return any(IPv4Address(address) in IPv4Network(cidr)
               for cidr in ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8"))


def local_session():
    if not sys.stdin.isatty() or os.getuid() == 0 or os.getenv("SSH_CONNECTION"):
        return False
    if str(os.getuid()) != Path("/etc/aquatrack-wifi-owner").read_text().strip():
        return False
    props = subprocess.check_output(
        ["/usr/bin/loginctl", "show-session", "self", "-p", "Remote", "-p", "Active", "-p", "Seat"],
        text=True, timeout=5).splitlines()
    return {"Remote=no", "Active=yes", "Seat=seat0"}.issubset(props)


class Wifi:
    def __init__(self, dbus):
        self.dbus = dbus
        self.bus = dbus.SystemBus()
        self.manager = self.interface(ROOT, NM)
        radios = [p for p in self.manager.GetDevices() if self.prop(p, "Device", "DeviceType") == 2]
        if len(radios) != 1:
            raise RuntimeError("Expected one Wi-Fi radio")
        self.radio = radios[0]
        current = self.prop(self.radio, "Device", "ActiveConnection")
        self.previous = self.prop(current, "Connection.Active", "Connection") if current != "/" else None
        self.profile = None

    def interface(self, path, interface):
        return self.dbus.Interface(self.bus.get_object(NM, path), interface)

    def prop(self, path, interface, name):
        return self.interface(path, "org.freedesktop.DBus.Properties").Get(NM + "." + interface, name)

    def start(self, name, password):
        d = self.dbus
        self.settings = {
            "connection": {"id": "AquaTrack home " + uuid.uuid4().hex[:8],
                           "type": "802-11-wireless", "uuid": str(uuid.uuid4()),
                           "autoconnect": d.Boolean(False), "autoconnect-priority": d.Int32(100)},
            "802-11-wireless": {"ssid": d.ByteArray(name.encode()), "mode": "infrastructure",
                                "security": "802-11-wireless-security"},
            "802-11-wireless-security": {"key-mgmt": "wpa-psk", "psk": password,
                                         "psk-flags": d.UInt32(0)},
            "ipv4": {"method": "auto"},
            "ipv6": {"method": "auto"},
        }
        path, self.active, _ = self.manager.AddAndActivateConnection2(
            self.settings, self.radio, "/", {"persist": "memory"})
        self.profile = self.interface(path, NM + ".Settings.Connection")

    def state(self):
        state = self.prop(self.active, "Connection.Active", "State")
        if state == 2:
            config = self.prop(self.active, "Connection.Active", "Ip4Config")
            if config != "/":
                for addr in self.prop(config, "IP4Config", "AddressData"):
                    if private(addr["address"]):
                        return str(addr["address"])
        if state in (3, 4):
            raise RuntimeError("Join failed")
        return None

    def commit(self):
        self.settings["connection"]["autoconnect"] = self.dbus.Boolean(True)
        self.profile.Update(self.settings)

    def restore(self):
        try:
            if self.profile:
                self.profile.Delete()
        finally:
            if self.previous and self.profile:
                self.manager.ActivateConnection(self.previous, self.radio, "/")


def join(wifi, name, password, sleep=time.sleep):
    if not valid(name, password):
        raise ValueError("Invalid Wi-Fi settings")
    saved = False
    try:
        wifi.start(name, password)
        for _ in range(45):
            address = wifi.state()
            if address:
                wifi.commit()
                saved = True
                return address
            sleep(1)
        raise TimeoutError()
    finally:
        if not saved:
            wifi.restore()


def main():
    if not local_session():
        raise SystemExit("Use the signed-in owner's local Raspberry Pi screen and keyboard.")
    import dbus
    print("AquaTrack home Wi-Fi\nUse your trusted WPA2 home network. Ethernet stays available.")
    wifi = Wifi(dbus)
    name = input("Wi-Fi name: ")
    secret = getpass.getpass("Wi-Fi password (hidden): ")
    if not valid(name, secret):
        print("Use a 1–32 byte name and an 8–63 character printable ASCII password.")
        return
    print("Connecting. Please keep this window open for up to 45 seconds.")
    address = join(wifi, name, secret)
    print("Wi-Fi saved. Connect your phone to the same network and open AquaTrack.")
    print("Hub: aquatrack.local    Manual address:", address)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        print("Could not save Wi-Fi. Check your password and radio, then try again. "
              "Previous saved networks are retained. Use Ethernet for recovery.")
    finally:
        if sys.stdin.isatty():
            input("Press Enter to close. ")

