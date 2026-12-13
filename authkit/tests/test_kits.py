"""The kits document Hades reads: the packages that are running, by kit name."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import authkit
from authkit import kits


def test_it_names_this_package_with_the_version_that_runs():
    found = kits.installed()
    assert found["authkit"] == authkit.__version__
    assert all(not name.startswith("montymi") for name in found)


def test_the_document_is_format_one():
    doc = kits.document()
    assert doc["montymi"] == 1 and doc["kits"] == kits.installed()


def test_the_route_is_public_and_serves_the_document():
    app = FastAPI()
    app.include_router(kits.router)
    got = TestClient(app).get("/.well-known/montymi/kits.json")
    assert got.status_code == 200
    assert got.json() == kits.document()


def test_an_unknown_attribute_is_still_an_error():
    with pytest.raises(AttributeError):
        _ = kits.nothing
