"""Loopback HTTP and fake NetworkManager only. No privileges, remote hosts or radio needed."""
import contextlib
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import hub_control as control
from hub_label import checked, generate, redeem
from hub_network import Radio, ADDRESS
import hub_page as web


class LabelPolicy(unittest.TestCase):
    def test_label_and_replay(self):
        label = checked(generate())
        other = checked(generate())
        for key in label:
            self.assertNotEqual(label[key], other[key])
        with tempfile.TemporaryDirectory() as state:
            visible = {label["wake"][0].encode()}
            self.assertFalse(redeem(label, {b"other"}, Path(state)))
            self.assertTrue(redeem(label, visible, Path(state)))
            self.assertFalse(redeem(dict(label), visible, Path(state)))
            self.assertTrue(redeem(label, {label["wake"][1].encode()}, Path(state)))

    def test_malformed_label(self):
        for key in ("password", "owner", "wake", "ssid"):
            with self.assertRaises(ValueError):
                checked(dict(generate(), **{key: ""}))

    def test_broker_revalidates_untrusted_form(self):
        owner = generate()["owner"]
        fields = dict(ssid="Home", password="synthetic", code=owner)
        self.assertEqual(control.candidate(json.dumps(fields).encode(), owner), ("Home", "synthetic"))
        for change in ({"code": "wrong"}, {"ssid": "x"*33}, {"ssid": "a\n"}, {"ssid": ""},
                       {"password": "short"}, {"password": "p"*64}, {"password": 12},
                       {"command": "restart"}, {"ssid": "á"*17}):
            self.assertIsNone(control.candidate(json.dumps(dict(fields, **change)).encode(), owner))
        for packet in (b"{}", b"null", b"[", b"x"*2049, b"\xff"):
            self.assertIsNone(control.candidate(packet, owner))

    def test_interface_allowlist(self):
        with self.assertRaises(ValueError):
            control.rules('wlan0"; drop')
        rules = control.rules("wlan0")
        self.assertIn('iifname "wlan0" drop', rules)
        self.assertIn('oifname "wlan0" drop', rules)
        self.assertNotIn("eth0", rules)
        self.assertNotIn("masquerade", rules)


class Browser(unittest.TestCase):
    def request(self, method="POST", path="/join", change=None, suffix="", origin=web.ORIGIN,
                host=ADDRESS, source="192.168.77.12"):
        class TestHandler(web.Handler):
            def setup(self):
                super().setup()
                # Simulate a DHCP address on the loopback test socket only.
                self.client_address = (source, 1234)

        with web.Page(("127.0.0.1", 0), TestHandler) as server:
            server.token = "token"
            server.channel = Mock()
            server.channel.recv.return_value = b"Y"
            server.timeout = 3
            thread = threading.Thread(target=server.handle_request)
            thread.start()
            try:
                client = http.client.HTTPConnection(*server.server_address, timeout=4)
                values = dict(code="synthetic", ssid="Test", password="dummy-password", token="token")
                values.update(change or {})
                body = urlencode(values) + suffix if method == "POST" else None
                client.request(method, path, body, {"Origin": origin, "Host": host,
                               "Content-Type": "application/x-www-form-urlencoded"})
                response = client.getresponse()
                data = response.read()
                self.assertNotIn(b"dummy-password", data)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertEqual(response.getheader("X-Frame-Options"), "DENY")
                self.assertEqual(response.getheader("Referrer-Policy"), "same-origin")
                client.close()
                return response.status, server.channel.sendall.called
            finally:
                thread.join(5)

    def test_page_and_submission(self):
        self.assertEqual(self.request("GET", "/"), (200, False))
        self.assertEqual(self.request(), (202, True))

    def test_host_origin_and_subnet(self):
        for kwargs in (dict(source="192.168.1.1"), dict(source="192.168.77.42"),
                       dict(host="aquatrack.local"), dict(origin="http://other.local"),
                       dict(origin="null"), dict(path="/join?secret=test")):
            self.assertEqual(self.request(**kwargs), (403, False))

    def test_csrf_and_invalid_forms(self):
        for kwargs in (dict(change={"token": "wrong"}), dict(suffix="&ssid=a"),
                       dict(suffix="%zz"), dict(suffix="x"*1030)):
            self.assertEqual(self.request(**kwargs), (400, False))


class Timing(unittest.TestCase):
    def test_short_outage_and_ethernet(self):
        policy = control.Schedule()
        radio = Mock()
        radio.wired.return_value = False
        radio.station.return_value = False
        with patch("hub_control.redeem", return_value=False):
            self.assertIsNone(policy.due(0, radio, {}))
            self.assertIsNone(policy.due(119, radio, {}))
            radio.wired.return_value = True
            self.assertIsNone(policy.due(120, radio, {}))
            self.assertFalse(control.provision(radio, {}, False))
            radio.prepare.assert_not_called()
            radio.wired.return_value = False
            self.assertIsNone(policy.due(130, radio, {}))
            self.assertIs(policy.due(250, radio, {}), False)
            policy.next_window = 370
            self.assertIsNone(policy.due(300, radio, {}))

    def test_online_trigger(self):
        policy = control.Schedule()
        radio = Mock()
        radio.wired.return_value = True
        with patch("hub_control.redeem", return_value=True):
            self.assertIs(policy.due(0, radio, {}), True)
            self.assertIsNone(policy.due(1, radio, {}))


class Transitions(unittest.TestCase):
    def setUp(self):
        self.radio = Mock()
        self.radio.ap = None
        self.radio.wired.return_value = False
        self.radio.station.return_value = False
        self.history = []
        for name in ("prepare", "open", "close", "connect", "resume"):
            getattr(self.radio, name).side_effect = lambda *args, name=name: self.history.append(name)

    def run_trial(self, result=("Home", "synthetic"), manual=False):
        def portal(*args):
            self.history.append("page")
            return result
        return control.provision(self.radio, generate(), manual, portal, lambda r: contextlib.nullcontext())

    def test_order(self):
        self.assertTrue(self.run_trial())
        self.assertEqual(self.history, ["prepare", "open", "page", "close", "connect"])

    def test_failed_password_restores(self):
        self.radio.connect.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_trial()
        self.assertEqual(self.history[-2:], ["close", "resume"])

    def test_cancel(self):
        self.assertFalse(self.run_trial(None))
        self.radio.connect.assert_not_called()
        self.radio.resume.assert_called_once()

    def test_wired_return(self):
        self.radio.wired.side_effect = [False, True]
        self.assertFalse(self.run_trial())
        self.radio.connect.assert_not_called()

    def test_firewall_failure_cannot_start_ap(self):
        @contextlib.contextmanager
        def deny(radio):
            raise PermissionError()
            yield

        with self.assertRaises(PermissionError):
            control.provision(self.radio, generate(), False, Mock(), deny)
        self.radio.open.assert_not_called()
        self.radio.connect.assert_not_called()

    def test_manual_with_ethernet(self):
        self.radio.wired.return_value = True
        self.assertTrue(self.run_trial(manual=True))
        self.assertEqual(self.history, ["prepare", "open", "page", "close", "connect"])

    def test_ap_failure(self):
        self.radio.open.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            self.run_trial()
        self.assertEqual(self.history, ["prepare", "close", "resume"])


class DBusAdapter(unittest.TestCase):
    def setUp(self):
        self.r = Radio.__new__(Radio)
        self.r.name = "wlan0"
        self.r.radio = "/wifi"
        self.r.dbus = Mock()
        for key in ("Boolean", "ByteArray", "Int32", "UInt32", "Array", "Dictionary"):
            setattr(self.r.dbus, key, lambda value, **kw: value)
        self.r.manager = Mock()
        self.r.manager.AddAndActivateConnection2.return_value = ("/new", "/active", {})
        self.r.interface = Mock()
        self.r.previous = None
        self.r.profile = None

    def test_ap_is_volatile(self):
        self.r.live = Mock(return_value=True)
        self.r.open(generate())
        config, dev, _, flags = self.r.manager.AddAndActivateConnection2.call_args.args
        self.assertEqual(dev, "/wifi")
        self.assertEqual(flags, {"persist": "volatile", "bind-activation": "dbus-client"})
        self.assertEqual(config["ipv4"]["method"], "manual")
        self.assertEqual(config["802-11-wireless-security"]["proto"], ["rsn"])
        self.assertFalse(config["connection"]["autoconnect"])

    def test_save_after_private_address_only(self):
        self.r.state = Mock(return_value="10.0.0.3")
        name = "Wi-Fi;$(ignored)"
        self.r.connect(name, "dummy-password")
        config, dev, _, options = self.r.manager.AddAndActivateConnection2.call_args.args
        self.assertEqual(dev, "/wifi")
        self.assertEqual(options, {"persist": "memory"})
        self.assertEqual(config["802-11-wireless"]["ssid"], name.encode())
        self.assertIsNone(self.r.settings)
        self.r.profile.Update.assert_called_once()
        self.assertTrue(self.r.profile.Update.call_args.args[0]["connection"]["autoconnect"])

    def test_failed_trial_is_discarded(self):
        self.r.state = Mock(side_effect=RuntimeError)
        with self.assertRaises(RuntimeError):
            self.r.connect("Home", "dummy-password")
        self.r.profile.Update.assert_not_called()
        self.r.profile.Delete.assert_called_once()
        self.r.manager.DeactivateConnection.assert_not_called()

    def test_private_ipv4_required_for_commit(self):
        self.r.active = "/active"
        self.r.prop = Mock(side_effect=[2, "/ip4", [{"address": "169.254.3.3"}],
                                        2, "/ip4", [{"address": "10.2.3.4"}]])
        self.assertIsNone(self.r.state())
        self.assertEqual(self.r.state(), "10.2.3.4")

    def test_ethernet_subnet_collision_fails_before_ap(self):
        self.r.prop = Mock(side_effect=[2, 0x40])
        self.r.manager.GetDevices.return_value = ["/wifi", "/ethernet"]
        self.r.addresses = Mock(return_value=[{"address": "192.168.77.42", "prefix": 24}])
        with self.assertRaises(RuntimeError):
            self.r.prepare()
        self.r.manager.AddAndActivateConnection2.assert_not_called()

    def test_ap_deactivation_targets_only_temporary_connection(self):
        self.r.ap = "/ap"
        self.r.interface.return_value.Get.return_value = ["/ap", "/ethernet"]
        self.r.prop = Mock(side_effect=["/", 2])
        self.r.close()
        self.r.manager.DeactivateConnection.assert_called_once_with("/ap")
        self.assertIsNone(self.r.ap)

    def test_previous_profile_reactivated_on_wifi_only(self):
        self.r.saved = "/previous"
        self.r.station = Mock(return_value=False)
        self.r.resume()
        self.r.manager.ActivateConnection.assert_called_once_with("/previous", "/wifi", "/")

