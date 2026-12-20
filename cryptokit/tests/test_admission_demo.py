import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

DEMO_PATH = Path(__file__).resolve().parents[1] / "examples" / "admission_demo.py"
spec = importlib.util.spec_from_file_location("admission_demo", DEMO_PATH)
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class AdmissionDemoTests(unittest.TestCase):
    def test_preserves_existing_operation_contract(self):
        fixture, payload = demo.load_fixture()
        statement = json.loads(payload)
        result = demo.demonstrate()
        self.assertEqual(result["operation_contract"], "symphony.admission/1")
        self.assertEqual(result["binding"], fixture["binding"])
        self.assertEqual(result["binding"]["ready_revision"], statement["ticket"]["ready_revision"])
        self.assertEqual(result["checks"]["cryptokit_verification"], "passed")
        self.assertEqual(result["checks"]["authkit_adapter"], "passed")
        self.assertEqual(result["authority"]["business_authorization"], "not_evaluated")
        self.assertEqual(result["authority"]["execution"], "not_performed")

    def test_cli_exports_public_interop_inputs_only(self):
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, str(DEMO_PATH), "--vector-dir", directory]
            output = subprocess.run(command, check=True, capture_output=True, text=True)
            result = json.loads(output.stdout)
            target = Path(directory)
            self.assertEqual({path.name for path in target.iterdir()}, {
                "ed.pub", "pq.pub", "ed.sig", "pq.sig", "payload", "transcript",
                "key-id", "purpose", "epoch",
            })
            _, payload = demo.load_fixture()
            self.assertEqual((target / "payload").read_bytes(), payload)
            self.assertEqual((target / "purpose").read_text(), demo.PURPOSE)
            self.assertEqual((target / "epoch").read_text(), "7")
            self.assertEqual(len((target / "ed.pub").read_bytes()), 32)
            self.assertEqual(len((target / "pq.pub").read_bytes()), 1952)
            self.assertFalse(result["private_keys_exported"])
            self.assertEqual(result["mode"], "isolated_fixture")


if __name__ == "__main__":
    unittest.main()
