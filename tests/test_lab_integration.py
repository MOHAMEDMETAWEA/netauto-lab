"""Integration tests against the real FRR lab. Skipped unless the lab is up.

Start it with: lab/local/frr-lab.sh up   (rootless)  or  containerlab deploy (see lab/frr)
Then: NETAUTO_LAB=1 pytest -m lab   (inventory chosen with NETAUTO_LAB_INVENTORY).
"""
import os

import pytest

from netauto import configtools
from netauto.drivers import get_driver
from netauto.inventory import load_inventory
from netauto.render import render_config
from netauto.validate import validate

INV = os.environ.get("NETAUTO_LAB_INVENTORY", "inventory/frr-local.yml")
pytestmark = [pytest.mark.lab, pytest.mark.skipif(not os.environ.get("NETAUTO_LAB"),
                                                  reason="set NETAUTO_LAB=1 with the FRR lab running")]


@pytest.fixture(scope="module")
def devices():
    return load_inventory(INV)


def push(dev, prune=True):
    drv = get_driver(dev)
    try:
        desired = render_config(dev, 'templates', dev.template)
        running = drv.get_running_config()
        cmds = (configtools.removal_commands(desired, running) if prune else []) + \
            configtools.to_commands(configtools.missing_lines(desired, running))
        if cmds:
            drv.send_commands(cmds)
            drv.save()
        return cmds
    finally:
        drv.close()


def test_push_converges_and_is_idempotent(devices):
    for d in devices:
        push(d)
    for d in devices:
        assert push(d) == [], f"{d.name} not idempotent"


def test_network_healthy_after_push(devices):
    results = validate(devices, get_driver, wait=60)
    bad = [c for c in results if not c.ok]
    assert not bad, bad


def test_drift_detected_and_repaired(devices):
    d = devices[0]
    drv = get_driver(d)
    drv.send_commands(["interface lo", "description drift-test", "exit"])
    drv.close()
    drv = get_driver(d)
    running = drv.get_running_config()
    drv.close()
    assert configtools.unified_diff(running, render_config(d, 'templates', d.template), d.name)
    push(d)
    drv = get_driver(d)
    running = drv.get_running_config()
    drv.close()
    assert configtools.unified_diff(running, render_config(d, 'templates', d.template), d.name) == ""
