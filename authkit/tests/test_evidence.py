import json
from dataclasses import replace

import pytest

from authkit import kits
from authkit.evidence import canonical, digest, public_configuration, runtime_report, tree_digest


def settings():
    return dict(
        gateway_clients=["gateway-2", "gateway-1"],
        required_roles=["player"],
        logout_redirects=["https://chess.test/"],
        backchannel_logout="https://chess.test/api/auth/backchannel-logout",
        secret_versions={"state_secret": "vault:state-v1", "client_secret": "vault:client-v1"},
    )


def test_public_configuration_selects_effective_values_and_never_secrets(cfg):
    effective = public_configuration(cfg, **settings())
    assert effective["roles_claim"] == cfg.roles_claim
    assert effective["token_auth"] == "basic"
    assert effective["gateway_clients"] == ["gateway-1", "gateway-2"]
    assert effective["secret_versions"]["client_secret"] == "vault:client-v1"
    data = canonical(effective)
    assert cfg.client_secret.encode() not in data
    assert cfg.state_secret not in data
    public = replace(cfg, token_auth="none", client_secret="")
    values = {**settings(), "secret_versions": {"state_secret": "vault:state-v1"}}
    assert public_configuration(public, **values)["token_auth"] == "none"


def test_missing_versions_and_secret_values_are_refused(cfg):
    for refs in [
        {},
        {"client_secret": "vault:client-v1"},
        {"state_secret": "vault:state-v1", "client_secret": cfg.client_secret},
        {"state_secret": cfg.state_secret.decode(), "client_secret": "vault:client-v1"},
        {**settings()["secret_versions"], "token": "vault:token-v1"},
    ]:
        with pytest.raises(ValueError):
            public_configuration(cfg, **{**settings(), "secret_versions": refs})


def test_actual_installed_tree_digest_covers_all_files_and_refuses_links(tmp_path):
    root = tmp_path / "authkit"
    root.mkdir()
    (root / "a.py").write_bytes(b"good")
    expected = digest(json.dumps([["a.py", digest(b"good")]], separators=(",", ":")).encode())
    assert tree_digest(root) == expected
    (root / "a.pyc").write_bytes(b"compiled")
    assert tree_digest(root) != expected
    (root / "a.pyc").unlink()
    (root / "link").symlink_to(root / "a.py")
    with pytest.raises(ValueError):
        tree_digest(root)


def test_runtime_report_extends_existing_reporting_without_authority(cfg, tmp_path):
    (tmp_path / "a.py").write_bytes(b"good")
    report = runtime_report(
        revision="a" * 40,
        origin="https://chess.test/",
        config=cfg,
        package_root=tmp_path,
        **settings(),
    )
    body = kits.document(runtime=report)
    assert body["kits"] == kits.installed()
    assert body["runtime"]["kind"] == "runtime-report"
    assert body["runtime"]["origin"] == "https://chess.test"
    assert body["runtime"]["config"] == digest(canonical(body["runtime"]["effective"]))
    for forbidden in ("checks", "verified", "receipt", "deployment_id", "image"):
        assert forbidden not in body["runtime"]
    # A caller cannot accidentally serialize AppConfig, including its secret fields.
    with pytest.raises(ValueError):
        kits.document(runtime=cfg)
    for revision, origin in [("main", "https://chess.test"), ("a" * 40, "https://u:p@chess.test")]:
        with pytest.raises(ValueError):
            runtime_report(
                revision=revision, origin=origin, config=cfg, package_root=tmp_path, **settings()
            )
