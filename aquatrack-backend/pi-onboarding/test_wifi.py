import unittest
from unittest.mock import Mock

from aqua_wifi import join, valid, private, local_session
from unittest.mock import patch


class WifiTests(unittest.TestCase):
    def test_validation(self):
        self.assertTrue(valid("Home", "eight123"))
        for ssid, pw in [("", "eight123"), ("a"*33, "eight123"), ("a", "short"),
                         ("home", "p"*64), ("a\n", "eight123")]:
            self.assertFalse(valid(ssid, pw))

    def test_addresses(self):
        self.assertTrue(private("172.20.10.4"))
        self.assertFalse(private("169.254.0.1"))
        self.assertFalse(private("8.8.8.8"))

    @patch("aqua_wifi.subprocess.check_output")
    @patch("aqua_wifi.Path.read_text", return_value="1000")
    @patch("aqua_wifi.os.getuid", create=True, return_value=1000)
    @patch("aqua_wifi.sys.stdin.isatty", return_value=True)
    def test_owner(self, tty, uid, owner, props):
        with patch.dict("os.environ", {"SSH_CONNECTION": ""}):
            props.return_value = "Remote=no\\nActive=yes\\nSeat=seat0".replace("\\n", "\n")
            self.assertTrue(local_session())
            uid.return_value = 1001
            self.assertFalse(local_session())
            uid.return_value = 1000
            props.return_value = "Remote=yes"
            self.assertFalse(local_session())

    def test_join(self):
        wifi = Mock()
        wifi.state.side_effect = [None, "192.168.1.2"]
        self.assertEqual(join(wifi, "Home", "eight123", Mock()), "192.168.1.2")
        wifi.commit.assert_called_once()
        wifi.restore.assert_not_called()

    def test_recovery(self):
        for stage in ("start", "state", "commit", "timeout"):
            with self.subTest(stage=stage):
                wifi = Mock()
                wifi.state.return_value = None if stage == "timeout" else "10.0.0.5"
                if stage != "timeout":
                    getattr(wifi, stage).side_effect = RuntimeError()
                with self.assertRaises((RuntimeError, TimeoutError)):
                    join(wifi, "Home", "eight123", Mock())
                wifi.restore.assert_called_once()
                if stage != "commit":
                    wifi.commit.assert_not_called()

