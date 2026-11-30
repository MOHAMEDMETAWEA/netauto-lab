"""Compliance rules: lines that must or must not appear in a running config."""
import re
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class Finding:
    rule: str
    ok: bool
    detail: str


def load_rules(path):
    return (yaml.safe_load(Path(path).read_text()) or {}).get("rules", [])


def run_audit(running, rules):
    findings = []
    for r in rules:
        pattern = re.compile(r["pattern"], re.MULTILINE)
        found = bool(pattern.search(running))
        must = r.get("type", "must_have") == "must_have"
        ok = found if must else not found
        verb = "present" if found else "absent"
        findings.append(Finding(r["name"], ok, f"{r.get('type', 'must_have')}: pattern {verb}"))
    return findings
