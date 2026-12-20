"""The resolver's recorded source must contain its exact input bytes."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "ci" / "generate-python-locks.py"
spec = importlib.util.spec_from_file_location("cryptokit_lock_generation", SCRIPT)
generation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generation)


class LockGenerationTests(unittest.TestCase):
    def test_only_committed_input_bytes_can_name_a_source_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

            git("init", "--quiet")
            names = ["cryptokit/ci/requirements-py311.in", "authkit/pyproject.toml",
                     "cryptokit/pyproject.toml", "cryptokit/ci/requirements-build.in",
                     "cryptokit/ci/generate-python-locks.py"]
            inputs = [repo / name for name in names]
            for path in inputs:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"committed fixture input\n")
            unrelated = repo / "unrelated.txt"
            unrelated.write_text("committed", encoding="utf-8")
            git("add", "--", *names, "unrelated.txt")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "--quiet", "-m", "Record the resolver inputs")
            source = git("rev-parse", "HEAD")

            # Neither unrelated edits nor existing generated outputs invalidate
            # the five recorded inputs, and checking them must not remove either.
            unrelated.write_text("unrelated edit", encoding="utf-8")
            output = repo / "output" / "requirements.txt"
            output.parent.mkdir()
            output.write_text("previous generated output", encoding="utf-8")
            self.assertEqual(generation.committed_input_source(repo, inputs), source)

            inputs[-1].write_bytes(b"edited helper input\n")
            with self.assertRaisesRegex(SystemExit, "input differs from HEAD"):
                generation.committed_input_source(repo, inputs)
            inputs[-1].write_bytes(b"committed fixture input\n")

            untracked = repo / "untracked.in"
            untracked.write_bytes(b"uncommitted input\n")
            with self.assertRaisesRegex(SystemExit, "input is not committed at HEAD"):
                generation.committed_input_source(repo, [*inputs[:-1], untracked])
            self.assertEqual(unrelated.read_text(encoding="utf-8"), "unrelated edit")
            self.assertEqual(output.read_text(encoding="utf-8"), "previous generated output")


if __name__ == "__main__":
    unittest.main()
