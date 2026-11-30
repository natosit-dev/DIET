"""Exercise the real launcher in an isolated temporary checkout; no Docker."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

SOURCE = Path(__file__).resolve().parents[2] / "ui/operator_run.py"


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "ui").mkdir()
        (self.root / "config").mkdir()
        target = self.root / "ui/operator_run.py"
        shutil.copyfile(SOURCE, target)
        spec = importlib.util.spec_from_file_location("operator_fixture", target)
        self.ops = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ops)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit",
                        "--allow-empty", "-qm", "fixture"], check=True)
        payload = (
            "import os,pathlib,time,sys; "
            "p=pathlib.Path(os.environ['EVIDENCE_DIR']); "
            "(p/'started').touch(); "
            "exec(\"while not (p/'release').exists():\\n time.sleep(.02)\"); "
            "print('fixture output'); sys.exit(7)"
        )
        (self.root / "config/operator-commands.json").write_text(json.dumps({
            "fixture": {"label": "Fixture", "argv": [sys.executable, "-c", payload], "prefix": "fixture"}
        }))

    def wait_for(self, predicate):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.02)
        self.fail("Timed out waiting for fixture")

    def test_detached_execution_lock_and_exit(self):
        name = self.ops.launch("fixture")
        run = self.ops.RUNS / name
        try:
            self.wait_for(lambda: (run / "started").exists())
            self.assertEqual(self.ops.active_run(), name)
            with self.assertRaisesRegex(RuntimeError, "Another UI execution"):
                self.ops.launch("fixture")
        finally:
            (run / "release").touch()
            self.wait_for(lambda: (run / "operator-exit.json").exists())
            self.wait_for(lambda: self.ops.active_run() is None)
        status = json.loads((run / "operator-exit.json").read_text())
        self.assertEqual(status["exit_code"], 7)
        self.assertIn("fixture output", (run / "operator.log").read_text())
        self.assertEqual(json.loads((run / "operator-run.json").read_text())["git_sha"],
                         self.ops.git("rev-parse", "HEAD"))

    def test_export_exact_bytes_and_exclusion(self):
        run = self.ops.RUNS / "example"
        run.mkdir(parents=True)
        body = b'{"result":"example"}\n'
        (run / "result.json").write_bytes(body)
        (run / "link").symlink_to(run / "result.json")
        self.assertEqual(self.ops.files(run), ["result.json"])
        with self.assertRaises(ValueError):
            self.ops.export(run, ["link"])
        with self.assertRaises(ValueError):
            self.ops.export(run, ["../secret"])
        data, digest = self.ops.export(run, ["result.json"])
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(z.read("artifacts/result.json"), body)
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["files"][0]["sha256"], hashlib.sha256(body).hexdigest())
        self.ops.MAX_EXPORT = 1
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.ops.export(run, ["result.json"])


    def test_nested_inventory_and_export(self):
        run = self.ops.RUNS / "nested"
        nested = run / "p019"
        nested.mkdir(parents=True)
        body = b'{"status":"PASS"}\n'
        (nested / "result.json").write_bytes(body)
        (nested / "receipt.key").write_bytes(b"not public")
        (nested / "ledger.sqlite").write_bytes(b"not an artifact")
        (nested / "authority").mkdir()
        (nested / "authority" / "secret.txt").touch()
        (run / "alias").symlink_to(nested, target_is_directory=True)
        (nested / "linked.json").symlink_to(nested / "result.json")
        self.assertEqual(self.ops.files(run), ["p019/result.json"])
        for bad in ("alias/result.json", "p019/linked.json", "p019/receipt.key",
                    "p019/authority/secret.txt", "p019/../p019/result.json"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.ops.export(run, [bad])
        self.assertEqual(self.ops.preview(nested / "result.json"), (body.decode(), False))
        data, _ = self.ops.export(run, ["p019/result.json"])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(z.read("artifacts/p019/result.json"), body)
            self.assertEqual(json.loads(z.read("manifest.json"))["files"][0]["path"], "p019/result.json")

    def test_verifier_wrapper_checks_pin_and_copies_public_inputs(self):
        run = self.ops.RUNS / "signed"
        public = run / "p023"
        public.mkdir(parents=True)
        artifacts = {"issuer.pub.pem": b"fixture public key", "directory.jws": b"directory",
                     "sender.jws": b"sender", "recipient.jws": b"recipient"}
        for name, raw in artifacts.items():
            (public / name).write_bytes(raw)
        # A stdlib-only CLI stub checks argument transport, NOT real cryptography.
        # The actual verifier has its own independent cryptographic CI suite.
        module = self.root / "src/diet_verify"
        module.mkdir(parents=True)
        (module / "verify.py").write_text(
            "import json,sys,pathlib\n"
            "a=sys.argv[1:]\n"
            "assert a[0]=='--issuer-key' and pathlib.Path(a[1]).read_bytes()==b'fixture public key'\n"
            "assert a[2:6]==['--issuer-id','diet-test-directory','--issuer-kid','diet-test-directory']\n"
            "assert a[6]=='--expected' and json.loads(pathlib.Path(a[7]).read_text())['tx_id']=='tx-1'\n"
            "assert [pathlib.Path(p).read_bytes() for p in a[8:]]==[b'directory',b'sender',b'recipient']\n"
            "print(json.dumps({'classification':'MATCH'}))\n"
        )
        expected = {"tx_id": "tx-1", "sender_id": "A", "recipient_id": "B", "operation": "op"}
        args = (run, "p023/issuer.pub.pem", "p023/directory.jws",
                ["p023/sender.jws", "p023/recipient.jws"], expected)
        with self.assertRaisesRegex(ValueError, "independent pin"):
            self.ops.verify_run(*args, "0" * 64)
        pin = hashlib.sha256(artifacts["issuer.pub.pem"]).hexdigest()
        result = self.ops.verify_run(*args, pin)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["report"]["classification"], "MATCH")
        self.assertEqual(result["issuer_pem_sha256_pin"], pin)
        self.assertEqual([e["sha256"] for e in result["inputs"]],
                         [hashlib.sha256(raw).hexdigest() for raw in artifacts.values()])
        (public / "issuer.pub.pem").write_bytes(b"-----BEGIN PRIVATE KEY-----")
        with self.assertRaisesRegex(ValueError, "Private key"):
            self.ops.verify_run(*args, hashlib.sha256(b"-----BEGIN PRIVATE KEY-----").hexdigest())


if __name__ == "__main__":
    unittest.main()
