"""Negative source identity regression for historical R21 acceptance metadata.

Test-only scratch; never invokes the metadata writer or modifies a release.
"""
import importlib.util
import pathlib
import tempfile
import unittest
from unittest.mock import patch

SCRIPT=pathlib.Path(__file__).with_name("build_r21_metadata.py")
SPEC=importlib.util.spec_from_file_location("fnh_r21_proof",SCRIPT)
R21=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(R21)


class HistoricalR21SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="fnh-r21-evidence-fixtures-")
        self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        self.patcher=patch.object(R21,"R",self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        (self.root/"evidence").mkdir()
        (self.root/"delivery"/"github_v4.2.0").mkdir(parents=True)

    def test_exact_attested_sources_are_the_only_accepted_paths(self):
        for relative in R21.R21_ATTESTED+(R21.R21_INSTALLER,):
            official=self.root/pathlib.PurePosixPath(relative)
            self.assertEqual(R21.trusted_r21_input(relative,relative),official)
            self.assertEqual(R21.trusted_r21_input(str(official),relative),official)
            self.assertEqual(
                R21.trusted_r21_input(relative.replace("/",chr(92)),relative),official
            )

    def test_traversal_foreign_and_similar_siblings_rejected(self):
        for relative in R21.R21_ATTESTED+(R21.R21_INSTALLER,):
            official=self.root/pathlib.PurePosixPath(relative)
            for supplied in (
                "../"+relative,
                "../../outside",
                str(self.root/"elsewhere"/official.name),
                str(official.parent/".."/official.parent.name/official.name),
                str(official)+".bak",
                "/etc/passwd",
                "",
            ):
                with self.subTest(relative=relative,supplied=supplied):
                    with self.assertRaisesRegex(ValueError,"R21_INPUT_SOURCE_NOT_CANONICAL"):
                        R21.trusted_r21_input(supplied,relative)
        with self.assertRaisesRegex(ValueError,"R21_INPUT_NOT_ATTESTED"):
            R21.trusted_r21_input("evidence/other.json","evidence/other.json")

    def test_symlink_leaf_and_parent_fail_closed(self):
        foreign=self.root/"foreign.json"
        foreign.write_text('{"foreign":true}',encoding="utf-8")
        item=self.root/pathlib.PurePosixPath(R21.R21_LIVE)
        try:
            item.symlink_to(foreign)
        except (OSError,NotImplementedError):
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError,"R21_INPUT_SYMLINK_NOT_TRUSTED"):
            R21.trusted_r21_input(R21.R21_LIVE,R21.R21_LIVE)
        item.unlink()
        (self.root/"evidence").rmdir()
        (self.root/"evidence").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError,"R21_INPUT_SYMLINK_NOT_TRUSTED"):
            R21.trusted_r21_input(R21.R21_LIVE,R21.R21_LIVE)

    def test_final_source_mismatch_fails_before_any_manifest_write(self):
        bad=str(self.root/"external-installer.exe")
        with patch("sys.argv",["build_r21_metadata.py","--phase","final","--installer",bad]):
            with patch.object(R21,"update_app_manifest",side_effect=AssertionError("MUTATED_BEFORE_PREFLIGHT")):
                with self.assertRaisesRegex(ValueError,"R21_INPUT_SOURCE_NOT_CANONICAL"):
                    R21.main()

    def test_canonical_but_unattested_installer_fails_before_any_write(self):
        candidate=self.root/pathlib.PurePosixPath(R21.R21_INSTALLER)
        candidate.write_bytes(b"FOREIGN_UNRELEASED_BYTES")
        with patch("sys.argv",["build_r21_metadata.py","--phase","final","--installer",R21.R21_INSTALLER]):
            with patch.object(R21,"update_app_manifest",side_effect=AssertionError("MUTATED_BEFORE_SHA")):
                with self.assertRaisesRegex(SystemExit,"R21_INSTALLER_IDENTITY_OR_SHA_MISMATCH"):
                    R21.main()


if __name__=="__main__":
    unittest.main(verbosity=2)
