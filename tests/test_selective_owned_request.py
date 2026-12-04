"""Exact-runner isolated negative contract for Selective* owned-job requests.

No service, VPN, network, release installation or real user's jobs folder is used.
"""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1] / "app" / "engine.py"
spec = importlib.util.spec_from_file_location("fnh_owned_jobs_test_engine", SOURCE)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class OwnedJobReadCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="fnh-selective-jobs-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.jobs = self.root / "jobs"
        self.jobs.mkdir()
        self.req = self.jobs / "request.json"
        self.payload = {"url": "https://owner.example/test", "domains": ["owner.example"]}
        self.req.write_text(json.dumps(self.payload), encoding="utf-8")
        patch = mock.patch.object(engine, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_regular_request_read(self):
        self.assertEqual(engine._read_selective_owned_request(str(self.req)), self.payload)

    def test_oversize_and_malformed_rejected(self):
        self.req.write_bytes(b"x" * 16385)
        with self.assertRaisesRegex(ValueError, "SELECTIVE_REQUEST_NOT_OWNED"):
            engine._read_selective_owned_request(str(self.req))
        self.req.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SELECTIVE_REQUEST_INVALID"):
            engine._read_selective_owned_request(str(self.req))

    def test_symlink_and_hardlink_rejected(self):
        elsewhere = self.root / "elsewhere.json"
        elsewhere.write_text('{"url":"https://attacker.example"}', encoding="utf-8")
        self.req.unlink()
        try:
            self.req.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("symlink unavailable")
        with self.assertRaisesRegex(ValueError, "SELECTIVE_REQUEST_NOT_OWNED"):
            engine._read_selective_owned_request(str(self.req))
        self.req.unlink()
        try:
            os.link(elsewhere, self.req)
        except (OSError, NotImplementedError):
            self.skipTest("hardlink unavailable")
        with self.assertRaisesRegex(ValueError, "SELECTIVE_REQUEST_NOT_OWNED"):
            engine._read_selective_owned_request(str(self.req))

    def test_swap_before_descriptor_open_rejected(self):
        actual_open = os.open
        original = self.root / "before-swap-original.json"
        foreign = json.dumps({"url": "https://attacker.example"})
        swapped = False

        def race(file, flags, *args, **kwargs):
            nonlocal swapped
            is_target = (file == self.req.name if "dir_fd" in kwargs else os.fspath(file) == str(self.req))
            if is_target and not swapped:
                swapped = True
                self.req.rename(original)
                self.req.write_text(foreign, encoding="utf-8")
            return actual_open(file, flags, *args, **kwargs)

        with mock.patch.object(engine.os, "open", side_effect=race):
            with self.assertRaisesRegex(ValueError, "SELECTIVE_REQUEST_NOT_OWNED"):
                engine._read_selective_owned_request(str(self.req))
        self.assertTrue(swapped)
        self.assertTrue(original.exists())
        self.assertIn("attacker.example", self.req.read_text(encoding="utf-8"))

    def test_swap_after_descriptor_open_rejected(self):
        actual_read = os.read
        original = self.root / "after-open-original.json"
        foreign = json.dumps({"url": "https://attacker.example"})
        swapped = False

        def race(fd, amount):
            nonlocal swapped
            if not swapped:
                swapped = True
                self.req.rename(original)
                self.req.write_text(foreign, encoding="utf-8")
            return actual_read(fd, amount)

        # POSIX can rename a name after open, while Windows normally denies a
        # rename of an open file. Both are safe: deny substituted paths or keep
        # reading the original, never consume the foreign request.
        response, denied = None, None
        with mock.patch.object(engine.os, "read", side_effect=race):
            try:
                response = engine._read_selective_owned_request(str(self.req))
            except ValueError as exc:
                denied = str(exc)
        self.assertTrue(swapped)
        if original.exists():
            self.assertEqual(denied, "SELECTIVE_REQUEST_NOT_OWNED")
            self.assertEqual(json.loads(original.read_text(encoding="utf-8")), self.payload)
            self.assertIn("attacker.example", self.req.read_text(encoding="utf-8"))
        else:
            self.assertTrue(self.req.exists())
            self.assertEqual(json.loads(self.req.read_text(encoding="utf-8")), self.payload)
            self.assertTrue(denied == "SELECTIVE_REQUEST_NOT_OWNED" or response == self.payload)


if __name__ == "__main__":
    unittest.main()
