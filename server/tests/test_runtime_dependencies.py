"""Verify the runtime lock follows the application pins, with a hash for every wheel."""
import json
from pathlib import Path
import re


def package(value):
    return value.lower().replace("_", "-")


def test_linux_wheels_match_runtime_requirements():
    root = Path(__file__).resolve().parents[1]
    expected = {}
    for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "Windows" in line:
            continue
        name, version = line.split("==")
        if name == "psycopg[binary]":
            expected["psycopg-binary"] = version
            name = "psycopg"
        expected[package(name)] = version

    locked = {}
    text = (root / "requirements-linux.lock").read_text(encoding="utf-8")
    for line in text.replace("\\\n", " ").splitlines():
        if not line or line.startswith("#"):
            continue
        requirement, *hashes = line.split()
        name, version = requirement.split("==")
        assert hashes and all(re.fullmatch(r"--hash=sha256:[0-9a-f]{64}", item) for item in hashes)
        assert package(name) not in locked
        locked[package(name)] = version
    assert locked == expected
    assert "pip" not in locked

    inventory = json.loads((root.parent / "docs" / "dependencies-server.json").read_text(encoding="utf-8"))
    assert {package(p["name"]): p["version"] for p in inventory["packages"]} == locked
