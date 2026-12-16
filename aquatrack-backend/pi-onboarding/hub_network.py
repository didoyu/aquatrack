"""NetworkManager adapter. Only the single Wi-Fi device is ever activated."""
from ipaddress import IPv4Network
import re
import time
import uuid

from aqua_wifi import NM, ROOT, Wifi, join, private

ADDRESS = "192.168.77.1"
SUBNET = IPv4Network("192.168.77.0/24")


class Radio(Wifi):
    def __init__(self, dbus):
        super().__init__(dbus)
        self.name = str(self.prop(self.radio, "Device", "Interface"))
        if not re.fullmatch("[a-zA-Z0-9_-]{1,15}", self.name):
            raise RuntimeError("Unsupported interface")
        self.ap = None
        self.saved = None

    def addresses(self, dev):
        path = self.prop(dev, "Device", "Ip4Config")
        if path == "/":
            return []
        return self.prop(path, "IP4Config", "AddressData")

    def usable(self, dev):
        return self.prop(dev, "Device", "State") == 100 and any(
            private(row["address"]) for row in self.addresses(dev))

    def wired(self):
        return any(self.prop(dev, "Device", "DeviceType") == 1 and self.usable(dev)
                   for dev in self.manager.GetDevices())

    def station(self):
        return self.prop(self.radio, "Device.Wireless", "Mode") == 2 and self.usable(self.radio)

    def visible(self):
        wireless = self.interface(self.radio, NM + ".Device.Wireless")
        try:
            wireless.RequestScan({})
        except self.dbus.DBusException:
            pass  # NM can rate-limit a scan. Read its existing AP cache.
        visible = set()
        for ap in wireless.GetAllAccessPoints():
            try:
                visible.add(bytes(self.prop(ap, "AccessPoint", "Ssid")))
            except self.dbus.DBusException:
                continue  # The scan cache can lose an AP while it is being read.
        return visible

    def prepare(self):
        if self.prop(self.radio, "Device.Wireless", "Mode") == 3:
            raise RuntimeError("Already hosting an AP")
        if not self.prop(self.radio, "Device.Wireless", "WirelessCapabilities") & 0x40:
            raise RuntimeError("No AP capability")
        for dev in self.manager.GetDevices():
            if dev != self.radio:
                for row in self.addresses(dev):
                    if SUBNET.overlaps(IPv4Network((str(row["address"]), int(row["prefix"])), strict=False)):
                        raise RuntimeError("Setup subnet already used")
        current = self.prop(self.radio, "Device", "ActiveConnection")
        self.saved = self.prop(current, "Connection.Active", "Connection") if current != "/" else None
        # join() may delete its own trial but restoration is managed by the outer state machine.
        self.previous = None
        self.profile = None

    def open(self, label):
        d = self.dbus
        settings = {
            "connection": {"id": "AquaTrack temporary hub", "type": "802-11-wireless",
                           "uuid": str(uuid.uuid4()), "interface-name": self.name,
                           "autoconnect": d.Boolean(False)},
            "802-11-wireless": {"ssid": d.ByteArray(label["ssid"].encode()), "mode": "ap",
                                "band": "bg", "ap-isolation": d.Int32(1)},
            "802-11-wireless-security": {"key-mgmt": "wpa-psk", "proto": ["rsn"],
                                         "pairwise": ["ccmp"], "group": ["ccmp"],
                                         "psk": label["password"]},
            "ipv4": {"method": "manual", "never-default": d.Boolean(True),
                     "address-data": d.Array([d.Dictionary(
                         {"address": ADDRESS, "prefix": d.UInt32(24)}, signature="sv")],
                         signature="a{sv}")},
            "ipv6": {"method": "disabled"},
        }
        _, self.ap, _ = self.manager.AddAndActivateConnection2(
            settings, self.radio, "/", {"persist": "volatile", "bind-activation": "dbus-client"})
        for _ in range(25):
            if self.live():
                return
            time.sleep(1)
        raise TimeoutError()

    def live(self):
        return (self.ap is not None and self.prop(self.radio, "Device", "ActiveConnection") == self.ap
                and self.prop(self.ap, "Connection.Active", "State") == 2
                and self.prop(self.radio, "Device.Wireless", "Mode") == 3
                and any(row["address"] == ADDRESS for row in self.addresses(self.radio)))

    def close(self):
        if self.ap is None:
            return
        if self.ap in self.interface(ROOT, "org.freedesktop.DBus.Properties").Get(NM, "ActiveConnections"):
            self.manager.DeactivateConnection(self.ap)
        for _ in range(15):
            if (self.prop(self.radio, "Device", "ActiveConnection") != self.ap
                    and self.prop(self.radio, "Device.Wireless", "Mode") != 3):
                self.ap = None
                return
            time.sleep(1)
        raise TimeoutError()

    def connect(self, name, password):
        try:
            return join(self, name, password)
        finally:
            self.settings = None  # Do not retain the submitted PSK between setup windows.

    def resume(self):
        if self.saved and not self.station():
            self.manager.ActivateConnection(self.saved, self.radio, "/")

