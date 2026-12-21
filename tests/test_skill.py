import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import projects
import simulator
import transport


class TestSkill(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.args = SimpleNamespace(repo=self.root, project="Example.xcodeproj",
                                    scheme="Example", include=["Example"], app="demo", cents=20)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        for name in ("Example.xcodeproj/project.pbxproj",
                     "Example.xcodeproj/xcshareddata/xcschemes/Example.xcscheme",
                     "Example/Main.swift", "Other/file"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("example")
        self.track()

    def track(self):
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)

    def test_manifest(self):
        (self.root / "Example/untracked").touch()
        files, entries = projects.source(self.args)
        self.assertEqual(len(files), 3)
        self.assertNotIn("Other/file", files)
        (self.root / "Example/Main.swift").write_text("changed")
        self.assertNotEqual(projects.fingerprint(entries),
                            projects.fingerprint(projects.source(self.args)[1]))

    def test_secret(self):
        (self.root / "Example/.env").touch()
        self.track()
        with self.assertRaises(ValueError):
            projects.source(self.args)

    def test_symlink(self):
        (self.root / "Example/link").symlink_to("../Other/file")
        self.track()
        with self.assertRaises(ValueError):
            projects.source(self.args)

    def test_escape(self):
        self.args.include = ["../"]
        with self.assertRaises(ValueError):
            projects.source(self.args)

    def test_storage(self):
        with self.assertRaises(ValueError):
            transport.put_archive("https://other.invalid/upload", b"", "approved.invalid")

    @patch.object(transport, "credits", return_value=300)
    @patch.object(simulator, "api")
    def test_cleanup_after_failed_build(self, api, credits):
        api.side_effect = [{"sessions": []}, {"session": {"id": "demo", "state": "ready"}},
                           {"session": {"state": "stopped", "cleanup_confirmed": True}}]
        with patch.object(simulator, "build", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            simulator.start(self.args, None)
        self.assertEqual(api.call_args_list[1].args[2]["limits"]["spend_cap_microunits"], "200000")
        api.assert_called_with("DELETE", "sessions/demo")
