"""Choose a new updater-compatible version after all existing version tags."""
import re
import subprocess
from pathlib import Path


def parse(text):
    match = re.fullmatch(r"v?(\d+(?:\.\d+){0,3})", text.strip())
    if not match:
        return None
    parts = tuple(map(int, match.group(1).split(".")))
    return parts + (0,) * (max(3, len(parts)) - len(parts))


def next_version(base, tags):
    current = parse(base)
    if current is None:
        raise ValueError("Неверная версия в avtootchet/__init__.py")
    versions = [v for tag in tags if (v := parse(tag)) is not None]
    if versions:
        latest = max(versions, key=lambda x: x + (0,) * (4 - len(x)))
        if current + (0,) * (4 - len(current)) <= latest + (0,) * (4 - len(latest)):
            current = latest[:-1] + (latest[-1] + 1,)
    return "v" + ".".join(map(str, current))


if __name__ == "__main__":
    source = (Path(__file__).resolve().parents[1] / "avtootchet" / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__\s*=\s*"([^"]+)"', source, re.MULTILINE)
    if not version:
        raise SystemExit("Версия программы не найдена")
    tags = subprocess.check_output(["git", "tag", "--list", "v*"], text=True).splitlines()
    print(next_version(version.group(1), tags))
