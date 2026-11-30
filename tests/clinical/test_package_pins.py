"""Offline tests of the selected IG archive identity, not a clinical test."""
import hashlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("bootstrap_ig_packages", ROOT / "tests/clinical/bootstrap_ig_packages.py")
bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(name, version, marker):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for filename, body in (("package/package.json", json.dumps({"name": name, "version": version}).encode()), ("package/marker", marker)):
            entry = tarfile.TarInfo(filename)
            entry.size = len(body)
            tar.addfile(entry, io.BytesIO(body))
    return data.getvalue()


class Response(io.BytesIO):
    url = "https://example.invalid/package.tgz"


class PackagePinTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.selection = json.loads((ROOT / "config/reference-stack.json").read_text())
        self.package = self.selection["implementation_guides"][0]
        self.selection["implementation_guides"] = [self.package]
        self.good = archive(self.package["name"], self.package["version"], b"good")
        self.changed = archive(self.package["name"], self.package["version"], b"changed")
        self.package["sha256"] = sha(self.good)
        self.selection_path = self.root / "selection.json"
        self.manifest = self.root / "manifest.json"
        self.filename = self.package["name"] + "-" + self.package["version"] + ".tgz"

    def download(self):
        return bootstrap.download_and_verify(self.package["name"], self.package["version"], self.package["published_path"], self.package["sha256"], self.root)

    def command(self, mode, *args):
        self.selection_path.write_text(json.dumps(self.selection))
        return subprocess.run([sys.executable, str(ROOT / "scripts/clinical-config.py"), mode, str(self.selection_path), *map(str, args)], capture_output=True, text=True)

    def test_exact_bytes(self):
        with patch.object(bootstrap.urllib.request, "urlopen", side_effect=lambda *a, **k: Response(self.good)):
            record = self.download()
        self.assertEqual(record["sha256"], self.package["sha256"])
        self.assertEqual((self.root / self.filename).read_bytes(), self.good)

    def test_same_identity_different_bytes_rejected(self):
        (self.root / self.filename).write_bytes(self.good)
        with patch.object(bootstrap.urllib.request, "urlopen", side_effect=lambda *a, **k: Response(self.changed)), patch.object(bootstrap.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                self.download()
        self.assertEqual((self.root / self.filename).read_bytes(), self.good)

    def test_mirror_fallback_requires_same_pin(self):
        with patch.object(bootstrap.urllib.request, "urlopen", side_effect=[Response(self.changed), Response(self.changed), Response(self.good)]), patch.object(bootstrap.time, "sleep"):
            record = self.download()
        self.assertEqual(record["sha256"], self.package["sha256"])

    def test_runtime_rejects_rewritten_manifest_and_archive(self):
        path = self.root / self.filename
        path.write_bytes(self.good)
        record = {"name": self.package["name"], "version": self.package["version"], "filename": self.filename, "sha256": sha(self.good)}
        self.manifest.write_text(json.dumps([record]))
        self.assertEqual(self.command("verify-packages", self.root, self.manifest).returncode, 0)
        path.write_bytes(self.changed)
        self.assertNotEqual(self.command("verify-packages", self.root, self.manifest).returncode, 0)
        record["sha256"] = sha(self.changed)
        self.manifest.write_text(json.dumps([record]))
        result = self.command("verify-packages", self.root, self.manifest)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("selected SHA-256", result.stderr)

    def test_duplicate_manifest_rejected(self):
        (self.root / self.filename).write_bytes(self.good)
        row = {"name": self.package["name"], "version": self.package["version"], "filename": self.filename, "sha256": sha(self.good)}
        self.manifest.write_text(json.dumps([row, row]))
        self.assertNotEqual(self.command("verify-packages", self.root, self.manifest).returncode, 0)

    def test_invalid_selection_digest(self):
        self.package["sha256"] = "not-a-digest"
        self.assertNotEqual(self.command("validate").returncode, 0)


if __name__ == "__main__":
    unittest.main()
