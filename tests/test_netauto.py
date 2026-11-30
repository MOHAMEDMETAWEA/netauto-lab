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
                    "ip address 1.1.1.1 255.255.255.0", "exit", "hostname z"]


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
    assert cmds == ["interface Gi1", "description a", "exit"]


def test_parse_keeps_lines_starting_with_end():
    # regression: lines such as "endpoint ..." were dropped by a prefix match on "end"
    pairs = configtools.parse("hostname a\nendpoint-tracker enable\nend\n")
    assert ("", "endpoint-tracker enable") in pairs
    assert ("", "end") not in pairs


def test_backup_file_ends_with_newline(tmp_path, monkeypatch):
    from netauto import drivers
    class Fake(drivers.BaseDriver):
        def get_running_config(self): return "no newline here"
    monkeypatch.setattr("netauto.cli.get_driver", lambda dev, sd: Fake())
    out = tmp_path / "bk"
    assert main(args("backup", tmp_path, "-o", str(out), "-d", "r1")) == 0
    assert next(out.glob("r1-*.cfg")).read_text().endswith("\n")


def test_read_only_netmiko_device_refuses_changes(devs, monkeypatch):
    import sys
    import types

    from netauto.drivers import NetmikoDriver
    sent = []
    class FakeConn:
        def __init__(self, **kw): pass
        def send_config_set(self, cmds): sent.append(cmds)
        def disconnect(self): pass
    monkeypatch.setitem(sys.modules, "netmiko", types.SimpleNamespace(ConnectHandler=FakeConn))
    monkeypatch.setenv("NETAUTO_PASSWORD", "x")
    devs[0].read_only = True
    drv = NetmikoDriver(devs[0])
    with pytest.raises(RuntimeError):
        drv.send_commands(["hostname x"])
    assert sent == []


FRR_SAMPLE = """frr version 10.4.5
!
hostname r1
!
interface eth1
 ip ospf area 0
exit
!
router bgp 65000
 bgp router-id 1.1.1.1
 neighbor 2.2.2.2 remote-as 65000
 !
 address-family ipv4 unicast
  network 1.1.1.1/32
 exit-address-family
exit
!
"""


def test_parse_nested_frr():
    pairs = configtools.parse(FRR_SAMPLE)
    assert ("router bgp 65000 > address-family ipv4 unicast", "network 1.1.1.1/32") in pairs
    assert ("interface eth1", "ip ospf area 0") in pairs
    assert all(l != "exit" for _, l in pairs)


def test_nested_commands_roundtrip():
    cmds = configtools.to_commands(configtools.parse(FRR_SAMPLE))
    assert "address-family ipv4 unicast" in cmds
    assert cmds.index("network 1.1.1.1/32") > cmds.index("address-family ipv4 unicast")


def test_removal_deletes_whole_extra_router_section():
    cmds = configtools.removal_commands("hostname r1\n", FRR_SAMPLE)
    assert "no router bgp 65000" in cmds


def test_removal_skips_replaced_description_and_negates_bare():
    running = "interface eth1\n description old\n ip ospf hello-interval 3\n"
    cmds = configtools.removal_commands("interface eth1\n description new\n", running)
    assert "no description" not in cmds and "no ip ospf hello-interval 3" in cmds
    cmds = configtools.removal_commands("interface eth1\n", running)
    assert "no description" in cmds


def test_parse_ignores_vtysh_warning_lines():
    text = "% Can't open configuration file /etc/frr/vtysh.conf due to 'No such file'\nhostname r1\n"
    assert configtools.parse(text) == [("", "hostname r1")]
