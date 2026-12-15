"""Automatic releases must always be newer than the existing version tags."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.next_release_version import next_version

assert next_version("0.12.1", ["v0.12.0", "v0.12.1"]) == "v0.12.2"
assert next_version("0.12.1", ["v0.12.10", "v0.12.9", "v0.12.11-beta"]) == "v0.12.11"
assert next_version("0.13.0", ["v0.12.99"]) == "v0.13.0"
assert next_version("1.0.0", ["v1.0.0.2"]) == "v1.0.0.3"
assert next_version("0.12.1", []) == "v0.12.1"
print("OK: automatic release versions")
