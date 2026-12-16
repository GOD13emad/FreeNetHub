"""Source-negative tests for CLI payload file identity; no product execution."""
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
import engine as E


class JobFileSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="fnh-job-payload-neg-")
        self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        (self.root/"jobs").mkdir()
        (self.root/"data").mkdir()
        p=patch.object(E,"ROOT",self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_provider_mode_is_reconstructed_from_program_owned_literals(self):
        for original in tuple(E.PORTS)+("AUTO","DIRECT","CUSTOM","CONSOLE","CHATGPT"):
            self.assertEqual(E.trusted_dispatch_mode(original),original)
        for malformed in ("../WARP","NODE/..","node","WARP ","CONSOLE" + chr(0),
                          "NODE" + chr(92) + "other", "", None, 4):
            with self.subTest(mode=malformed):
                with self.assertRaises(ValueError):
                    E.trusted_dispatch_mode(malformed)
        engine_source=(ROOT/"app"/"engine.py").read_text(encoding="utf-8")
        self.assertIn("mode=trusted_dispatch_mode(ns.mode)",engine_source)
        self.assertIn("dispatch(ns.action,mode,ns.payload)",engine_source)
        self.assertNotIn("dispatch(ns.action,ns.mode,ns.payload)",engine_source)
        self.assertIn("progress('در حال انجام درخواست','AUTO')",engine_source)
        self.assertNotIn("progress('در حال انجام درخواست',mode)",engine_source)

    def test_exact_random_file_identity_for_four_action_kinds(self):
        for action,prefix,ext in (
            ("Import","bridge-import-",".txt"),
            ("NodeMeta","node-meta-",".json"),
            ("NodeImport","node-import-",".txt"),
            ("NodeImportUrl","node-sub-",".json")
        ):
            leaf=prefix+E.uuid.uuid4().hex+ext
            path=self.root/"jobs"/leaf
            with self.subTest(action=action):
                self.assertEqual(E.trusted_ui_payload_file(action,str(path)),path)
                self.assertEqual(E.trusted_ui_payload_file(action,"jobs/"+leaf),path)
                self.assertEqual(E.trusted_ui_payload_file(action,"jobs"+chr(92)+leaf),path)

    def test_hostile_sources_never_reach_foreign_file(self):
        foreign=self.root/"foreign.txt"
        foreign.write_bytes(b"FOREIGN_USER_DATA")
        for action,prefix,ext in (
            ("Import","bridge-import-",".txt"),
            ("NodeMeta","node-meta-",".json"),
            ("NodeImport","node-import-",".txt"),
            ("NodeImportUrl","node-sub-",".json")
        ):
            leaf=prefix+E.uuid.uuid4().hex+ext
            owned=self.root/"jobs"/leaf
            for raw in (
                str(foreign), "/etc/passwd", str(self.root/"jobs"/".."/leaf),
                str(owned)+".bak", str(owned).replace("jobs","other"),
                str(self.root/"jobs"/(prefix+"not-a-uuid"+ext)),
                str(owned)+"; echo UNTRUSTED", "", 4, None,
                "jobs/"+prefix+"a"*32+".exe",
            ):
                with self.subTest(action=action,raw=raw):
                    with self.assertRaises(ValueError):
                        E.trusted_ui_payload_file(action,raw)
                    self.assertEqual(foreign.read_bytes(),b"FOREIGN_USER_DATA")

    def test_owned_root_or_leaf_symlink_rejected(self):
        outside=self.root/"outside.txt"
        outside.write_bytes(b"FOREIGN_USER_DATA")
        leaf=self.root/"jobs"/("node-import-"+E.uuid.uuid4().hex+".txt")
        try: leaf.symlink_to(outside)
        except (OSError,NotImplementedError):self.skipTest("symlink not available")
        with self.assertRaisesRegex(ValueError,"JOB_REQUEST_SYMLINK_NOT_TRUSTED"):
            E.trusted_ui_payload_file("NodeImport",str(leaf))
        leaf.unlink()
        (self.root/"jobs").rmdir()
        (self.root/"jobs").symlink_to(self.root,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,"JOB_SPOOL_NOT_TRUSTED"):
            E.trusted_ui_payload_file("NodeImport",str(leaf))
        self.assertEqual(outside.read_bytes(),b"FOREIGN_USER_DATA")

    def test_file_dialog_stages_user_source_without_deleting_it(self):
        ui=(ROOT/"app"/"FreeNetHub.ps1").read_text(encoding="utf-8-sig")
        self.assertNotIn("Start-Work 'NodeImport' 'AUTO' $d.FileName",ui)
        self.assertNotIn("Start-Work 'Import' ([string]$sender.Tag) $d.FileName",ui)
        self.assertGreaterEqual(ui.count("[IO.File]::Copy($source.FullName,$p,$false)"),2)
        self.assertGreaterEqual(ui.count("JOB_SPOOL_NOT_TRUSTED"),2)

    def test_fixed_settings_request_only(self):
        exact=self.root/"jobs"/"settings-request.json"
        self.assertEqual(E.trusted_ui_payload_file("Settings",str(exact)),exact)
        with self.assertRaisesRegex(ValueError,"JOB_REQUEST_SOURCE_NOT_CANONICAL"):
            E.trusted_ui_payload_file("Settings",str(self.root/"jobs"/"foreign.json"))

    def test_dispatch_rejects_foreign_payload_before_any_read(self):
        foreign=self.root/"external.json"
        foreign.write_bytes(b"FOREIGN_USER_DATA")
        for action,mode in (("Import","WEBTUNNEL"),("NodeMeta","NODE"),
                            ("NodeImport","AUTO"),("NodeImportUrl","NODE"),
                            ("Settings","AUTO")):
            with self.subTest(action=action):
                with self.assertRaises(ValueError):
                    E.dispatch(action,mode,str(foreign))
        self.assertEqual(foreign.read_bytes(),b"FOREIGN_USER_DATA")

    def test_staged_file_consumed_and_foreign_input_untouched(self):
        foreign=self.root/"foreign.txt"
        foreign.write_text("USER_CHOSEN_ORIGINAL",encoding="utf-8")
        staged=self.root/"jobs"/("node-import-"+E.uuid.uuid4().hex+".txt")
        staged.write_text(foreign.read_text(encoding="utf-8"),encoding="utf-8")
        with patch.object(E,"node_import_text",return_value={"imported":1}) as impl:
            result=E.dispatch("NodeImport","AUTO",str(staged))
        self.assertEqual(result,{"imported":1})
        impl.assert_called_once()
        self.assertFalse(staged.exists())
        self.assertEqual(foreign.read_text(encoding="utf-8"),"USER_CHOSEN_ORIGINAL")


if __name__=="__main__":
    unittest.main(verbosity=2)
