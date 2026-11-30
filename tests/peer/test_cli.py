"""Exercise actual participant CLI processes with a labeled counting stub."""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path

from test_peer import BODY, STUB, Stub, free_port


class CliTests(unittest.TestCase):
    def test_separate_processes_and_offline_authority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            backend = HTTPServer(("127.0.0.1", 0), Stub)
            backend.calls, backend.drop, backend.at_dispatch = [], False, None
            thread = threading.Thread(target=backend.serve_forever, daemon=True)
            thread.start()
            process = None
            try:
                port = free_port()
                args = [sys.executable, "-m"]
                prepared = subprocess.run([*args, "diet_peer.provision", str(root), f"https://localhost:{free_port()}",
                                           f"https://localhost:{port}", f"http://127.0.0.1:{backend.server_port}"],
                                          capture_output=True, timeout=20)
                self.assertEqual(0, prepared.returncode, prepared.stderr)
                shutil.rmtree(root / "authority")
                a, b = root / "sender-A", root / "recipient-B"
                body, descriptor = a / "request.json", a / "descriptor.json"
                body.write_bytes(BODY)
                process = subprocess.Popen([*args, "diet_peer", str(b), "serve"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertTrue(select.select([process.stdout], [], [], 10)[0], "recipient not ready")
                self.assertEqual(b"READY\n", process.stdout.readline())
                cli = [*args, "diet_peer", str(a)]
                frozen = subprocess.run([*cli, "freeze", "recipient-B", "cli-tx", str(body), str(descriptor)], capture_output=True, timeout=10)
                self.assertEqual(0, frozen.returncode, frozen.stderr)
                observations = []
                for filename in ("first.bin", "replay.bin"):
                    result = a / filename
                    sent = subprocess.run([*cli, "send", "recipient-B", str(body), str(descriptor), str(result)], capture_output=True, timeout=15)
                    self.assertEqual(0, sent.returncode, sent.stderr)
                    observations.append(json.loads(sent.stdout))
                    self.assertEqual(STUB, result.read_bytes())
                self.assertEqual(observations[0], observations[1])
                self.assertEqual("recorded", observations[0]["outcome"])
                self.assertEqual(1, len(backend.calls))
                # Offline historical export must not depend on live directory
                # availability or the receipt private key, even after restart.
                for directory, role, other in [(a, "sender", "recipient-B"), (b, "recipient", "sender-A")]:
                    (directory / "directory.jws").unlink()
                    (directory / "receipt.key").unlink()
                    exported = directory / "public-only"
                    proc = subprocess.run([*args, "diet_peer", str(directory), "export", role, other, "cli-tx", str(exported)],
                                          capture_output=True, timeout=15)
                    self.assertEqual(0, proc.returncode, proc.stderr)
                    manifest = json.loads((exported / "manifest.json").read_bytes())
                    self.assertEqual(role, manifest["role"])
                    self.assertTrue(any(x.get("receipt") for x in manifest["observations"]))
                    self.assertEqual(set(manifest["artifacts"]) | {"manifest.json"}, {p.name for p in exported.iterdir()})
                    for path in exported.iterdir():
                        self.assertNotIn(b"PRIVATE KEY", path.read_bytes())
                print(f"CLI_PROCESSES: issuer absent; recipient pid={process.pid}; two separate sender invocations; counting stub calls=1; offline export without live directory or signing key", flush=True)
            finally:
                if process is not None:
                    process.terminate()
                    try:
                        process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                backend.shutdown()
                thread.join(5)
                backend.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
