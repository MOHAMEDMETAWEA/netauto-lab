from pathlib import Path
import pytest

from netauto import audit, configtools
from netauto.cli import main
from netauto.drivers import MockDriver
from netauto.inventory import load_inventory, select
from netauto.render import render_config

ROOT = Path(__file__).resolve().parent.parent
INV = str(ROOT / "inventory/devices.yml")
TPL = str(ROOT / "templates")
RULES = str(ROOT / "inventory/compliance.yml")


@pytest.fixture
def devs():
    return load_inventory(INV)


def args(cmd, tmp_path, *extra):
    return [cmd, "-i", INV, "-t", TPL, "--state-dir", str(tmp_path), *extra]


def test_inventory_defaults_merge(devs):
    r1 = devs[0]
    assert r1.name == "r1" and r1.vars["domain"] == "lab.example.net"
    assert len(r1.vars["interfaces"]) == 2


def test_select_unknown_device(devs):
    with pytest.raises(KeyError):
        select(devs, ["nope"])


def test_render_contains_expected_lines(devs):
    text = render_config(devs[0], TPL)
    assert "hostname r1" in text
    assert "interface GigabitEthernet0/0\n description uplink to r2" in text
    assert " ip address 10.1.12.1 255.255.255.252" in text
    assert " transport input ssh" in text


def test_render_missing_variable_fails(devs):
    devs[0].vars.pop("domain")
    with pytest.raises(Exception):
        render_config(devs[0], TPL)


def test_parse_and_missing_lines():
    running = "hostname a\ninterface Gi0\n description x\n"
    desired = "hostname a\ninterface Gi0\n description y\n"
    assert configtools.missing_lines(desired, running) == [("interface Gi0", "description y")]
    assert configtools.extra_lines(desired, running) == [("interface Gi0", "description x")]


def test_to_commands_groups_children():
    cmds = configtools.to_commands([("interface Gi0", "description y"),
                                    ("interface Gi0", "ip address 1.1.1.1 255.255.255.0"),
                                    ("", "hostname z")])
    assert cmds == ["interface Gi0", "description y",
                    "ip address 1.1.1.1 255.255.255.0", "hostname z"]


def test_mock_driver_applies_and_persists(devs, tmp_path):
    d = MockDriver(devs[0], tmp_path)
    d.send_commands(["interface Loopback0", "description router id"])
    d.save()
    again = MockDriver(devs[0], tmp_path).get_running_config()
    assert " description router id" in again
    assert " description temp" not in again


def test_audit_rules_flag_baseline(devs, tmp_path):
    running = MockDriver(devs[0], tmp_path).get_running_config()
    results = {f.rule: f.ok for f in audit.run_audit(running, audit.load_rules(RULES))}
    assert results["No telnet on vty"] is False
    assert results["No stale NTP server"] is False


def test_full_flow_drift_push_converges(tmp_path, capsys):
    assert main(args("diff", tmp_path)) == 1           # baseline drifts
    assert main(args("push", tmp_path)) == 0           # dry run
    assert main(args("diff", tmp_path)) == 1           # dry run changed nothing
    assert main(args("push", tmp_path, "--apply", "--prune")) == 0
    assert main(args("diff", tmp_path)) == 0           # converged
    assert main(args("audit", tmp_path, "-r", RULES)) == 0
    capsys.readouterr()
    assert main(args("push", tmp_path, "--apply", "--prune")) == 0
    assert "already in sync" in capsys.readouterr().out   # idempotent


def test_backup_writes_files(tmp_path):
    out = tmp_path / "bk"
    assert main(args("backup", tmp_path, "-o", str(out))) == 0
    assert len(list(out.glob("r*.cfg"))) == 2


def test_unknown_device_returns_error(tmp_path):
    assert main(args("diff", tmp_path, "-d", "zzz")) == 2


def test_netmiko_driver_needs_password(devs, monkeypatch):
    from netauto.drivers import NetmikoDriver
    monkeypatch.delenv("NETAUTO_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        NetmikoDriver(devs[0])


def test_to_commands_no_duplicate_section_header():
    cmds = configtools.to_commands([("", "interface Gi1"), ("interface Gi1", "description a")])
    assert cmds == ["interface Gi1", "description a"]
