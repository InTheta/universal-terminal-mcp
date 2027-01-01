import os
import tempfile
import unittest
from unittest.mock import patch
import utm


class Mock:
    def __init__(self, k):
        self.name = k
        self.target = k + ":example"
        self.revision = "r1"
        self.idle = True
        self.sent = []

    def list(self):
        return {self.target: {"client": "test"}}

    def snapshot(self, t):
        return "password=hidden\n$ ", self.revision, self.idle

    def send(self, t, r, cmd):
        self.sent.append((t, r, cmd))


class Policy(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, UTM_HOME=folder.name))
        self.d = Mock("win")
        self.t = self.d.target
        self.enterContext(patch.object(utm, "driver", lambda t: self.d))
        self.enterContext(patch.object(utm, "drivers", lambda: {self.d.name: self.d}))

    def request(self):
        utm.grant(self.t, "ask")
        key = utm.propose(self.t, "r1", "echo hello")["request"]
        with utm.db() as c:
            r = dict(c.execute("SELECT * FROM queue WHERE id=?", (key,)).fetchone())
        return key, r

    def test_default(self):
        self.assertEqual(utm.targets(), [])
        with self.assertRaises(ValueError):
            utm.read(self.t)
        utm.grant(self.t, "read")
        self.assertNotIn("hidden", utm.read(self.t)["screen"])
        with self.assertRaises(ValueError):
            utm.propose(self.t, "r1", "echo hi")

    def test_invalid(self):
        for cmd in (
            "",
            "echo foo\nexit",
            "echo x\r",
            "a\x03",
            "x" * 1025,
            "exit",
            "kill 1",
            "rm foo",
            "token=foo",
            "a\x1b",
        ):
            with self.assertRaises(ValueError):
                utm.validate(cmd)

    def test_denied(self):
        k, r = self.request()
        utm.decide(k, r, False)
        self.assertEqual(utm.status(k), "denied")
        self.assertEqual(self.d.sent, [])

    def test_changed(self):
        k, r = self.request()
        self.d.revision = "r2"
        with self.assertRaises(ValueError):
            utm.decide(k, r, True)
        self.assertEqual(utm.status(k), "rejected")
        self.assertEqual(self.d.sent, [])

    def test_expiry(self):
        k, r = self.request()
        with patch.object(utm.time, "time", return_value=r["expiry"] + 2):
            with self.assertRaises(ValueError):
                utm.decide(k, r, True)
            self.assertEqual(utm.status(k), "expired")

    def test_busy(self):
        k, r = self.request()
        self.d.idle = False
        with self.assertRaises(ValueError):
            utm.decide(k, r, True)
        self.assertFalse(self.d.sent)

    def test_revocation(self):
        k, r = self.request()
        utm.grant(self.t, "off")
        with self.assertRaises(ValueError):
            utm.decide(k, r, True)
        self.assertEqual(utm.status(k), "revoked")

    def test_replacement(self):
        k, r = self.request()
        r["cmd"] = "different"
        with self.assertRaises(ValueError):
            utm.decide(k, r, True)
        self.assertFalse(self.d.sent)

    def test_double_queue(self):
        self.request()
        with self.assertRaises(ValueError):
            utm.propose(self.t, "r1", "another")

    def test_uncertain(self):
        k, r = self.request()
        with patch.object(self.d, "send", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                utm.decide(k, r, True)
        self.assertEqual(utm.status(k), "uncertain")
        with self.assertRaises(ValueError):
            utm.decide(k, r, True)

    def test_each_backend(self):
        for backend in ["win", "tmux", "iterm", "terminal"]:
            self.d = Mock(backend)
            self.t = self.d.target
            k, r = self.request()
            utm.decide(k, r, True)
            self.assertEqual(self.d.sent, [(self.t, "r1", "echo hello")])
            with self.assertRaises(ValueError):
                utm.decide(k, r, True)
            self.assertEqual(utm.status(k), "submitted")
