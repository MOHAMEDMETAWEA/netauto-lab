"""Post-change validation: is the network actually healthy after a push?

Runs against devices whose driver has a show() method (the exec/FRR driver).
"""
import json
import time
from dataclasses import dataclass, asdict


@dataclass
class Check:
    device: str
    name: str
    ok: bool
    detail: str

    def as_dict(self):
        return asdict(self)


def _json(drv, cmd):
    return json.loads(drv.show(cmd))


def check_device(dev, drv):
    """OSPF neighbours Full, BGP sessions Established, every peer loopback routed."""
    out = []
    peers = list(dev.vars.get("bgp_neighbors", []))
    expected_ospf = len(dev.vars.get("interfaces", []))
    try:
        nbrs = _json(drv, "show ip ospf neighbor json").get("neighbors", {})
        full = [n for n, v in nbrs.items() if any(x.get("nbrState", "").startswith("Full") for x in v)]
        out.append(Check(dev.name, "ospf neighbors full", len(full) >= expected_ospf,
                         f"{len(full)}/{expected_ospf} full ({', '.join(sorted(full)) or 'none'})"))
        summary = _json(drv, "show bgp summary json").get("ipv4Unicast", {}).get("peers", {})
        up = [p for p in peers if summary.get(p, {}).get("state") == "Established"]
        out.append(Check(dev.name, "bgp sessions established", len(up) == len(peers),
                         f"{len(up)}/{len(peers)} established"))
        routes = _json(drv, "show ip route json")
        missing = [p for p in peers if f"{p}/32" not in routes]
        out.append(Check(dev.name, "peer loopbacks routed", not missing,
                         "all present" if not missing else "missing " + ", ".join(missing)))
    except Exception as e:  # device unreachable or output not JSON
        out.append(Check(dev.name, "device reachable", False, str(e)[:200]))
    return out


def validate(devices, get_driver, state_dir=".mock", wait=0, interval=3):
    """Run checks for all devices; retry for up to `wait` seconds while routing converges."""
    deadline = time.time() + wait
    while True:
        results = []
        for dev in devices:
            drv = get_driver(dev, state_dir)
            try:
                if not hasattr(drv, "show"):
                    continue
                results += check_device(dev, drv)
            finally:
                drv.close()
        if all(c.ok for c in results) or time.time() >= deadline:
            return results
        time.sleep(interval)
