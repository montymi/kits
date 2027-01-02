import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

module = importlib.util.spec_from_file_location(
    "ci_promotion", Path(__file__).resolve().parents[1] / "scripts/promotion.py"
)
promotion = importlib.util.module_from_spec(module)
module.loader.exec_module(promotion)


def fixture(tmp_path):
    source = tmp_path / "candidate"
    (source / ".github").mkdir(parents=True)
    spec = {
        "origin": "https://pilot.montymi.com",
        "dockerfile": "Dockerfile",
        "authkit_path": "/opt/authkit",
        "config_path": "/app/public-config.json",
        "manifest_path": "/app/entry.json",
        "commands": {
            k: {"argv": ["python3", "/checks/" + k], "timeout_s": 30}
            for k in promotion.CHECKS
        },
    }
    (source / ".github/promotion.json").write_bytes(promotion.canonical(spec))
    args = SimpleNamespace(
        source=source,
        repo="montymi/pilot",
        revision="a" * 40,
        output=tmp_path / "promotion.json",
    )
    return args, spec


def test_fixed_check_schema_and_no_missing_skipped_or_substituted_result(tmp_path):
    args, spec = fixture(tmp_path)
    assert promotion.spec(args.source / ".github/promotion.json") == spec
    for name in promotion.CHECKS:
        promotion.checked_receipt(
            promotion.canonical({"check": name, "outcome": "success", "skipped": 0}),
            name,
        )
        for bad in [
            {"check": name, "outcome": "success", "skipped": 1},
            {"check": "other", "outcome": "success", "skipped": 0},
            {"check": name, "outcome": "skipped", "skipped": 0},
            {},
        ]:
            with pytest.raises(ValueError):
                promotion.checked_receipt(promotion.canonical(bad), name)
    del spec["commands"]["revoked"]
    (args.source / ".github/promotion.json").write_bytes(promotion.canonical(spec))
    with pytest.raises(ValueError):
        promotion.spec(args.source / ".github/promotion.json")


def test_build_tests_only_the_exact_immutable_image_without_host_credentials(tmp_path):
    args, _ = fixture(tmp_path)
    calls = []
    digest = "sha256:" + "b" * 64
    config = {"issuer": "https://idp.example", "secret_versions": {"state": "vault:v1"}}
    manifest = {"repo": args.repo, "url": "https://pilot.montymi.com", "id": "pilot"}

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[:3] == ["git", "rev-parse", "HEAD"]:
            return args.revision.encode()
        if argv[:3] == ["docker", "buildx", "build"]:
            Path(argv[argv.index("--metadata-file") + 1]).write_text(
                json.dumps({"containerimage.digest": digest})
            )
        if argv[:2] == ["docker", "create"]:
            return ("c" * 64).encode()
        if argv[:2] == ["docker", "cp"]:
            target = Path(argv[-1])
            if target.name == "authkit":
                target.mkdir()
                (target / "a.py").write_bytes(b"real image code")
            else:
                target.write_bytes(
                    promotion.canonical(
                        config if target.name == "config.json" else manifest
                    )
                )
        if argv[:2] == ["docker", "run"]:
            assert "ghcr.io/montymi/pilot@" + digest in argv
            assert argv[argv.index("-e") + 1] == "PROMOTION_TEST_CONTEXT"
            assert "GITHUB_TOKEN" not in argv and "GH_TOKEN" not in argv
            check = argv[-1].split("/")[-1]
            return promotion.canonical(
                {"check": check, "outcome": "success", "skipped": 0}
            )
        return b""

    context = json.dumps(
        {"kind": "disposable", "tenant_id": "test", "issuer": "https://idp.example"}
    )
    with (
        patch.dict(os.environ, PROMOTION_TEST_CONTEXT=context),
        patch.object(promotion, "run", run),
    ):
        promotion.build(args)
    record = json.loads(args.output.read_bytes())
    assert record["release"]["image"] == digest
    assert record["checks"] == {k: "success" for k in ("build", *promotion.CHECKS)}
    assert sum(c[:2] == ["docker", "run"] for c in calls) == 6
    assert any(c[:2] == ["docker", "rm"] for c in calls)
    assert "tenant_id" not in args.output.read_text()


def test_failed_check_never_writes_an_artifact_and_setup_requires_disposable_context(
    tmp_path,
):
    args, _ = fixture(tmp_path)
    args.output.write_bytes(b"stale passing evidence")
    with patch.dict(os.environ, PROMOTION_TEST_CONTEXT=""), pytest.raises(ValueError):
        promotion.build(args)
    assert not args.output.exists()
    # Empty-success commands cannot masquerade as an executed auth check.
    with pytest.raises(ValueError):
        promotion.checked_receipt(b"", "pkce")


def test_record_binds_the_source_and_all_checks():
    release = {
        k: "sha256:" + "a" * 64 for k in ("image", "config", "manifest", "authkit")
    }
    release.update(revision="b" * 40, origin="https://pilot.montymi.com")
    checks = {k: "success" for k in ("build", *promotion.CHECKS)}
    assert promotion.record(release, checks, "b" * 40)["release"] == release
    for check in checks:
        with pytest.raises(ValueError):
            promotion.record(release, {**checks, check: "skipped"}, "b" * 40)
    with pytest.raises(ValueError):
        promotion.record(release, checks, "c" * 40)
