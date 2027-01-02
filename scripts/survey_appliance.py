#!/usr/bin/env python3
"""List what a NetBotz holds: names and types only, never values.

The result is safe to share, for example to report on a model that nobody has
tried yet. It uses the login in .env, or in devices/ID.env.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from netbotz_dashboard.client import ApplianceError, Client  # noqa: E402
from netbotz_dashboard.config import ConfigError, load  # noqa: E402


def short(tag: str) -> str:
    return tag[:-4] if tag.endswith("-val") else tag


def numbered(name: str) -> str:
    """parm_0, parm_1, and so on are one entry."""
    return re.sub(r"_\d+$", "_N", name)


def survey(document: bytes) -> dict[str, dict]:
    """By class path: how many variables, and the names and types in them."""
    classes: dict[str, dict] = {}
    for variable in ET.fromstring(document).findall("variable"):
        path = variable.get("classpath") or "/"
        entry = classes.setdefault(path, {"count": 0, "types": set(), "fields": {}, "details": {}})
        entry["count"] += 1
        for element in variable:
            if element.tag == "metadata":
                for value in element:
                    slot = numbered(element.get("slotid") or "")
                    entry["details"].setdefault(slot, set()).add(short(value.tag))
                continue
            entry["types"].add(short(element.tag))
            for field in element.findall("struct-element"):
                for value in field:
                    name = numbered(field.get("fieldid") or "")
                    entry["fields"].setdefault(name, set()).add(short(value.tag))
    return classes


def markdown(classes: dict[str, dict], model: str) -> str:
    def names(found: dict[str, set[str]]) -> str:
        return ", ".join(f"`{n}` {'/'.join(sorted(t))}" for n, t in sorted(found.items()))

    total = sum(c["count"] for c in classes.values())
    lines = [
        f"# What a {model} holds",
        "",
        "Made by `scripts/survey_appliance.py`. It lists names and types only. Query a",
        'class with `<type-class-query class="NAME"/>`, where NAME is the last part of its',
        "path. See [the XML reference](xml-reference.md).",
        "",
        f"{len(classes)} classes, {total} variables.",
    ]
    for path, entry in sorted(classes.items()):
        lines += ["", f"## {path}", ""]
        lines.append(f"- Variables: {entry['count']}, type {', '.join(sorted(entry['types']))}")
        if entry["fields"]:
            lines.append(f"- Fields: {names(entry['fields'])}")
        if entry["details"]:
            lines.append(f"- Details: {', '.join(f'`{d}`' for d in sorted(entry['details']))}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="main", help="id of a further unit")
    args = parser.parse_args()
    try:
        device = next((d for d in load(ROOT / ".env").devices if d.id == args.device), None)
        if device is None:
            raise ConfigError(f"there is no device {args.device}")
        client = Client(
            device.host, device.port, device.username, device.password,
            tls=device.tls, fingerprint=device.fingerprint, timeout=90,
        )  # fmt: skip
        document = client.everything()
        model = client.product()
    except (ApplianceError, ConfigError, OSError) as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1
    name = " ".join(
        filter(None, (model["name"], f"({model['model']}), firmware", model["firmware"]))
    )
    print(markdown(survey(document), name), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
