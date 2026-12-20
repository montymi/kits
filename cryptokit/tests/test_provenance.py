"""Functional checks for the CI record's dependency and artifact bindings."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "ci" / "provenance.py"
spec = importlib.util.spec_from_file_location("cryptokit_provenance", SCRIPT)
provenance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provenance)


class ProvenanceTests(unittest.TestCase):
    def test_lock_generation_manifest_rejects_stale_inputs_and_output(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            inputs = ["cryptokit/ci/requirements-py311.in", "authkit/pyproject.toml",
                      "cryptokit/pyproject.toml", "cryptokit/ci/requirements-build.in",
                      "cryptokit/ci/generate-python-locks.py"]
            for name in inputs:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("recorded input", encoding="utf-8")
            lock = repo / "cryptokit/ci/requirements-py311.txt"
            lock.write_text("recorded lock", encoding="utf-8")
            data = {
                "schema": "cryptokit.python-lock-generation/1", "generated_from_commit": "c" * 40,
                "python": "3.11.18", "implementation": "CPython",
                "inputs": [provenance.file_record(repo / name, repo) for name in inputs],
                "output": {"filename": lock.name, "sha256": provenance.file_record(lock, repo)["sha256"]},
            }
            lock.with_suffix(".metadata.json").write_text(json.dumps(data), encoding="utf-8")
            with patch.object(provenance.platform, "python_version", return_value="3.11.18"), \
                    patch.object(provenance.platform, "python_implementation", return_value="CPython"):
                result = provenance.generation_manifest(lock, provenance.file_record(lock, repo)["sha256"], repo)
                self.assertEqual(result["generated_from_commit"], "c" * 40)
                self.assertEqual(result["path"], "cryptokit/ci/requirements-py311.metadata.json")
                helper = repo / "cryptokit/ci/generate-python-locks.py"
                helper.write_text("changed resolver helper", encoding="utf-8")
                with self.assertRaisesRegex(provenance.EvidenceError, "input differs from checkout"):
                    provenance.generation_manifest(lock, provenance.file_record(lock, repo)["sha256"], repo)
                helper.write_text("recorded input", encoding="utf-8")
                lock.write_text("changed output lock", encoding="utf-8")
                with self.assertRaisesRegex(provenance.EvidenceError, "lock differs"):
                    provenance.generation_manifest(lock, provenance.file_record(lock, repo)["sha256"], repo)
                lock.write_text("recorded lock", encoding="utf-8")
                with patch.object(provenance.platform, "python_version", return_value="3.11.19"):
                    with self.assertRaisesRegex(provenance.EvidenceError, "interpreter differs"):
                        provenance.generation_manifest(lock, provenance.file_record(lock, repo)["sha256"], repo)

    def test_hash_locked_requirements_and_installed_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            lock = repo / "requirements.txt"
            lock.write_text("# complete environment\nPyJWT[crypto]==2.10.1 \\\n    --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8")
            pins, records = provenance.python_locks([lock], repo)
            self.assertEqual(pins, {"pyjwt": "2.10.1"})
            self.assertEqual(records[0]["path"], "requirements.txt")
            packages = [SimpleNamespace(metadata={"Name": name}, version=version) for name, version in
                        {"PyJWT": "2.10.2", "montymi-authkit": "0.4.1", "montymi-cryptokit": "0.0.1"}.items()]
            with patch.object(provenance.metadata, "distributions", return_value=packages):
                with self.assertRaisesRegex(provenance.EvidenceError, "installed version differs"):
                    provenance.installed_packages(pins)
            for invalid in ("PyJWT>=2.10.1\n", "PyJWT==2.10.1\n", "-r other-lock.txt\n"):
                lock.write_text(invalid, encoding="utf-8")
                with self.assertRaises(provenance.EvidenceError):
                    provenance.python_locks([lock], repo)

    def test_candidate_digest_is_bound_to_the_installed_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            versions = {"montymi-authkit": "0.4.1", "montymi-cryptokit": "0.0.1"}
            distributions = {}
            for name, version in versions.items():
                stem = name.replace("-", "_")
                wheel = target / f"{stem}-{version}-py3-none-any.whl"
                with zipfile.ZipFile(wheel, "w") as archive:
                    archive.writestr(f"{stem}-{version}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n")
                digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
                direct = json.dumps({"url": "file:///private/runner/path.whl", "archive_info": {"hashes": {"sha256": digest}}})
                distributions[name] = SimpleNamespace(read_text=lambda field, value=direct: value)
            with patch.object(provenance.metadata, "distribution", side_effect=distributions.__getitem__):
                records = provenance.candidate_wheels(target, versions)
                self.assertEqual(len(records), 2)
                self.assertNotIn("private", json.dumps(records))
                self.assertNotIn(directory, json.dumps(records))
                wheel = next(target.glob("montymi_authkit-*.whl"))
                # Same name/version, different wheel bytes: version matching alone
                # must not attach a new candidate digest to an older installation.
                with zipfile.ZipFile(wheel, "a") as archive:
                    archive.writestr("added.txt", "different candidate")
                with self.assertRaisesRegex(provenance.EvidenceError, "differs from the installed archive"):
                    provenance.candidate_wheels(target, versions)

    def test_both_candidates_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(provenance.EvidenceError, "both candidate wheels"):
                provenance.candidate_wheels(Path(directory), {})

    def test_checkout_and_pull_request_head_stay_distinct(self):
        environment = {"GITHUB_SHA": "a" * 40, "GITHUB_EVENT_NAME": "pull_request",
                       "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2", "GITHUB_JOB": "cryptokit",
                       "PRIVATE_TOKEN": "must not be copied", "HOME": "/private/runner"}
        with patch.object(provenance, "command", side_effect=["a" * 40, ""]):
            source, ci = provenance.source_record(Path("."), environment, "b" * 40, "c" * 40)
        self.assertEqual(source["checked_out_commit"], "a" * 40)
        self.assertEqual(source["pull_request_head"], "b" * 40)
        self.assertEqual(ci["run_id"], 123)
        self.assertNotIn("private", json.dumps({"source": source, "ci": ci}))
        self.assertNotIn("PRIVATE_TOKEN", json.dumps({"source": source, "ci": ci}))
        with patch.object(provenance, "command", side_effect=["a" * 40, " M source.py"]):
            with self.assertRaisesRegex(provenance.EvidenceError, "uncommitted"):
                provenance.source_record(Path("."), environment, None, None)

    def test_rust_record_requires_the_pinned_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            manifest, lock = repo / "Cargo.toml", repo / "Cargo.lock"
            manifest.write_text('[package]\nname = "fixture"\nversion = "0.0.1"\n', encoding="utf-8")
            (repo / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1.100.1"\n', encoding="utf-8")
            lock.write_text('version = 4\n[[package]]\nname = "fixture"\nversion = "0.0.1"\n', encoding="utf-8")
            with patch.object(provenance, "command", side_effect=["rustc 1.100.1 (fixture)", "cargo 1.100.0 (fixture)"]):
                record = provenance.rust_record(manifest, lock, repo)
            self.assertEqual(record["toolchain"]["channel"], "1.100.1")
            self.assertEqual(record["lock"]["path"], "Cargo.lock")
            self.assertEqual(record["packages"], [{"name": "fixture", "version": "0.0.1"}])
            self.assertNotIn(directory, json.dumps(record))
            with patch.object(provenance, "command", side_effect=["rustc 1.99.0 (fixture)", "cargo 1.99.0 (fixture)"]):
                with self.assertRaisesRegex(provenance.EvidenceError, "differs from the toolchain pin"):
                    provenance.rust_record(manifest, lock, repo)


if __name__ == "__main__":
    unittest.main()
