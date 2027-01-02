"""Bind installed runtime modules and conformance evidence to the exact wheel archive."""

import hashlib
import importlib
import importlib.metadata
import json
import platform
import sys
import zipfile
from pathlib import Path

wheel, output = map(Path, sys.argv[1:])
dist = importlib.metadata.distribution("montymi-observationkit")
expected_version = wheel.name.split("-")[1]
if dist.version != expected_version:
    raise RuntimeError("Installed ObservationKit version differs from its candidate")
origin = json.loads(dist.read_text("direct_url.json") or "null")
digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
if not origin or origin.get("archive_info", {}).get("hashes", {}).get("sha256") != digest:
    raise RuntimeError("Installed distribution does not record this wheel's digest")
modules = []
with zipfile.ZipFile(wheel) as archive:
    for name in sorted(archive.namelist()):
        if not name.startswith("observationkit/") or not name.endswith(".py"):
            continue
        module_name = name.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        # Module names come from the wheel under test, whose digest was checked above.
        # nosemgrep: opengrep-rules.python.lang.security.audit.non-literal-import
        module = importlib.import_module(module_name)
        installed = Path(module.__file__).resolve()
        expected = Path(dist.locate_file(name)).resolve()
        if installed != expected or installed.read_bytes() != archive.read(name):
            raise RuntimeError(f"Imported {module_name} does not match the installed wheel")
        modules.append({"name": module_name, "sha256": hashlib.sha256(installed.read_bytes()).hexdigest()})
report = {
    "package": "montymi-observationkit", "version": dist.version,
    "python": platform.python_version(), "wheel": wheel.name, "wheel_sha256": digest,
    "installed_origin": origin, "modules": modules,
    "dependencies": {name: importlib.metadata.version(name)
                     for name in ("httpx", "fastapi", "flask", "django", "pytest")},
}
output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
print(json.dumps(report, sort_keys=True))
