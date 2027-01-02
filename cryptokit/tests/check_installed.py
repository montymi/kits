"""Confirm conformance checks import built distributions, not editable source trees."""

import importlib.metadata
import json
from pathlib import Path
import sys

import authkit
import cryptography
import cryptokit

repo = Path(__file__).resolve().parents[2]
for module, source in ((authkit, repo / "authkit" / "src"), (cryptokit, repo / "cryptokit" / "src")):
    if Path(module.__file__).resolve().is_relative_to(source):
        raise RuntimeError(f"{module.__name__} must be installed from its candidate wheel")

print(json.dumps({
    "python": sys.version.split()[0],
    "cryptography": cryptography.__version__,
    "montymi-authkit": importlib.metadata.version("montymi-authkit"),
    "montymi-cryptokit": importlib.metadata.version("montymi-cryptokit"),
    "candidate_wheel_imports": "confirmed",
}, sort_keys=True))
