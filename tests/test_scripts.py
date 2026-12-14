"""The scripts that guard a release are tested like code: they decide what gets published."""

import hashlib
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_wheel
import pin_candidate

LOCK = """\
fastapi==0.1 \\
    --hash=sha256:aaa
montymi-authkit @ https://example.test/authkit-v0.3.1/montymi_authkit-0.3.1-py3-none-any.whl \\
    --hash=sha256:0000000000000000000000000000000000000000000000000000000000000000
    # via -r requirements.in
montymi-langkit @ https://example.test/langkit-v0.4.0/montymi_langkit-0.4.0-py3-none-any.whl \\
    --hash=sha256:1111111111111111111111111111111111111111111111111111111111111111
    # via -r requirements.in
"""


def wheel(tmp_path, name, files):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        for member, text in files.items():
            z.writestr(member, text)
    return path


def test_a_candidate_wheel_replaces_its_kits_entry_with_its_own_hash(tmp_path):
    built = wheel(
        tmp_path, "montymi_authkit-0.3.2-py3-none-any.whl", {"authkit/__init__.py": ""}
    )
    out, swapped, unused = pin_candidate.swap(LOCK, [built])
    digest = hashlib.sha256(built.read_bytes()).hexdigest()
    assert swapped == ["montymi-authkit"] and unused == []
    assert (
        f"montymi-authkit @ {built.resolve().as_uri()} \\\n    --hash=sha256:{digest}"
        in out
    )
    assert "authkit-v0.3.1" not in out  # the old release is gone
    assert (
        "langkit-v0.4.0" in out and out.count("fastapi==0.1") == 1
    )  # nothing else moved


def test_the_extras_survive_and_the_via_comment_stays(tmp_path):
    lock = LOCK.replace("montymi-langkit @", "montymi-langkit[fastapi] @")
    built = wheel(
        tmp_path, "montymi_langkit-0.5.0-py3-none-any.whl", {"langkit/__init__.py": ""}
    )
    out, swapped, _ = pin_candidate.swap(lock, [built])
    assert swapped == ["montymi-langkit"]
    assert (
        "montymi-langkit[fastapi] @ file://" in out
        and "# via -r requirements.in" in out
    )


def test_a_prefix_names_the_wheel_where_a_container_will_have_it(tmp_path):
    built = wheel(
        tmp_path, "montymi_authkit-0.3.2-py3-none-any.whl", {"authkit/__init__.py": ""}
    )
    digest = hashlib.sha256(built.read_bytes()).hexdigest()
    out, swapped, _ = pin_candidate.swap(LOCK, [built], prefix="/wheels/")
    assert swapped == ["montymi-authkit"]
    assert (
        f"montymi-authkit @ file:///wheels/{built.name} \\\n    --hash=sha256:{digest}"
        in out
    )
    assert str(tmp_path) not in out  # nothing of the build machine's paths


def test_a_wheel_the_lock_does_not_name_changes_nothing_and_is_reported(tmp_path):
    built = wheel(
        tmp_path,
        "montymi_coachkit-0.1.0-py3-none-any.whl",
        {"coachkit/__init__.py": ""},
    )
    out, swapped, unused = pin_candidate.swap(LOCK, [built])
    assert out == LOCK and swapped == [] and unused == [built.name]


def kit(tmp_path, files):
    root = tmp_path / "kit"
    for rel, text in files.items():
        path = root / "src" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_a_wheel_with_every_source_file_passes(tmp_path):
    root = kit(tmp_path, {"pkg/__init__.py": "", "pkg/fixtures/cases.json": "{}"})
    built = wheel(
        tmp_path,
        "pkg-1-py3-none-any.whl",
        {"pkg/__init__.py": "", "pkg/fixtures/cases.json": "{}"},
    )
    assert check_wheel.missing(root, built) == []


def test_a_data_file_the_build_left_out_is_found(tmp_path):
    """The bug a source install cannot see: package data not declared, so not in the wheel."""
    root = kit(tmp_path, {"pkg/__init__.py": "", "pkg/fixtures/cases.json": "{}"})
    built = wheel(tmp_path, "pkg-1-py3-none-any.whl", {"pkg/__init__.py": ""})
    assert check_wheel.missing(root, built) == ["pkg/fixtures/cases.json"]


def test_caches_and_egg_info_are_not_source(tmp_path):
    root = kit(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/__pycache__/x.pyc": "",
            "pkg.egg-info/PKG-INFO": "",
        },
    )
    built = wheel(tmp_path, "pkg-1-py3-none-any.whl", {"pkg/__init__.py": ""})
    assert check_wheel.missing(root, built) == []


# --- check_tarball: an npm kit's tarball -------------------------------------------------------

import io
import json
import tarfile

import check_tarball


def tarball(tmp_path, files, exports):
    path = tmp_path / "kit-1.0.0.tgz"
    members = {"package.json": json.dumps({"name": "kit", "exports": exports}), **files}
    with tarfile.open(path, "w:gz") as tar:
        for name, text in members.items():
            data = text.encode()
            info = tarfile.TarInfo(f"package/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def npm_kit(tmp_path, files):
    root = tmp_path / "pkg"
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def test_a_tarball_with_every_source_file_and_export_passes(tmp_path):
    root = npm_kit(tmp_path, {"src/index.tsx": "x", "src/tokens.css": "y"})
    built = tarball(
        tmp_path,
        {"src/index.tsx": "x", "src/tokens.css": "y"},
        {".": "./src/index.tsx", "./tokens.css": "./src/tokens.css"},
    )
    assert check_tarball.problems(root, built) == []


def test_a_source_file_npm_pack_left_out_is_found(tmp_path):
    root = npm_kit(tmp_path, {"src/index.tsx": "x", "src/tokens.css": "y"})
    built = tarball(tmp_path, {"src/index.tsx": "x"}, {".": "./src/index.tsx"})
    assert check_tarball.problems(root, built) == ["the tarball lacks src/tokens.css"]


def test_an_export_that_points_at_nothing_is_found(tmp_path):
    root = npm_kit(tmp_path, {"src/index.tsx": "x"})
    built = tarball(
        tmp_path,
        {"src/index.tsx": "x"},
        {".": "./src/index.tsx", "./preset": "./src/preset.js"},
    )
    assert check_tarball.problems(root, built) == [
        "exports names ./src/preset.js, which is not in the tarball"
    ]


def test_nested_export_conditions_are_followed(tmp_path):
    root = npm_kit(tmp_path, {"src/index.tsx": "x"})
    built = tarball(
        tmp_path,
        {"src/index.tsx": "x"},
        {".": {"import": "./src/index.tsx", "types": "./src/missing.d.ts"}},
    )
    assert len(check_tarball.problems(root, built)) == 1


def test_consumer_has_nothing_to_try_without_an_authkit_tarball(tmp_path):
    """A release of another kit has no authkit tarball: next-template uses only authkit, so the
    consumer check says so and passes instead of failing a release that cannot affect it."""
    import subprocess

    (tmp_path / "montymi-designkit-0.1.0.tgz").write_bytes(b"")
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run(
        [str(root / "scripts" / "consumer.sh"), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert "nothing to try" in done.stderr


def test_consumer_refuses_to_run_without_a_folder():
    import subprocess

    root = Path(__file__).resolve().parents[1]
    done = subprocess.run(
        [str(root / "scripts" / "consumer.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
