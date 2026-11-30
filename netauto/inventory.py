"""Load the device inventory (YAML)."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Device:
    name: str
    host: str
    platform: str = "cisco_ios"
    driver: str = "mock"          # "mock", "netmiko" or "exec"
    username: str = ""
    port: int = 0                  # 0 = driver default
    read_only: bool = False        # refuse push --apply (shared or public devices)
    config_command: str = "show running-config"
    template: str = "ios_base.j2"
    timeout: int = 30
    exec_cmd: str = ""             # exec driver: command prefix ending in vtysh; {name} = device name
    vars: dict = field(default_factory=dict)


def load_inventory(path):
    data = yaml.safe_load(Path(path).read_text()) or {}
    defaults = data.get("defaults", {})
    devices = []
    for name, d in (data.get("devices") or {}).items():
        merged = {**defaults, **d}
        merged_vars = {**defaults.get("vars", {}), **d.get("vars", {})}
        devices.append(Device(
            name=name,
            host=merged.get("host", name),
            platform=merged.get("platform", "cisco_ios"),
            driver=merged.get("driver", "mock"),
            username=merged.get("username", ""),
            port=int(merged.get("port", 0)),
            read_only=bool(merged.get("read_only", False)),
            config_command=merged.get("config_command", "show running-config"),
            template=merged.get("template", "ios_base.j2"),
            timeout=int(merged.get("timeout", 30)),
            exec_cmd=merged.get("exec_cmd", ""),
            vars=merged_vars,
        ))
    if not devices:
        raise ValueError(f"no devices found in {path}")
    return devices


def select(devices, names=None):
    if not names:
        return devices
    wanted = set(names)
    found = [d for d in devices if d.name in wanted]
    missing = wanted - {d.name for d in found}
    if missing:
        raise KeyError(f"unknown device(s): {', '.join(sorted(missing))}")
    return found
