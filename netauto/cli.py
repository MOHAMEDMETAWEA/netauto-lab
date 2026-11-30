"""Command line interface: netauto render|diff|audit|backup|push."""
import argparse
import datetime
import sys
from pathlib import Path

from . import audit as audit_mod
from . import configtools
from .drivers import get_driver
from .inventory import load_inventory, select
from .render import render_config


def _common(p):
    p.add_argument("-i", "--inventory", default="inventory/devices.yml")
    p.add_argument("-t", "--templates", default="templates")
    p.add_argument("-d", "--device", action="append", help="limit to a device (repeatable)")
    p.add_argument("--state-dir", default=".mock", help="where the mock driver keeps state")


def build_parser():
    ap = argparse.ArgumentParser(prog="netauto", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    _common(sub.add_parser("render", help="print the desired config"))
    _common(sub.add_parser("diff", help="show running vs desired"))
    a = sub.add_parser("audit", help="check running configs against rules")
    _common(a)
    a.add_argument("-r", "--rules", default="inventory/compliance.yml")
    v = sub.add_parser("validate", help="post-change checks: OSPF, BGP, routes (FRR devices)")
    _common(v)
    v.add_argument("--wait", type=int, default=0, help="retry up to N seconds while routing converges")
    b = sub.add_parser("backup", help="save running configs to files")
    _common(b)
    b.add_argument("-o", "--out", default="backups")
    p = sub.add_parser("push", help="send missing lines (dry run unless --apply)")
    _common(p)
    p.add_argument("--apply", action="store_true", help="really change the device")
    p.add_argument("--prune", action="store_true",
                   help="also remove top-level and child lines not in the desired config")
    return ap


def _devices(args):
    return select(load_inventory(args.inventory), args.device)


def cmd_render(args):
    for dev in _devices(args):
        print(f"### {dev.name}")
        print(render_config(dev, args.templates, dev.template))
    return 0


def cmd_diff(args):
    drift = 0
    for dev in _devices(args):
        drv = get_driver(dev, args.state_dir)
        try:
            running = drv.get_running_config()
        finally:
            drv.close()
        d = configtools.unified_diff(running, render_config(dev, args.templates, dev.template), dev.name)
        print(f"### {dev.name}: " + ("in sync" if not d else "DRIFT"))
        if d:
            drift += 1
            print(d)
    return 1 if drift else 0


def cmd_audit(args):
    rules = audit_mod.load_rules(args.rules)
    failed = 0
    for dev in _devices(args):
        drv = get_driver(dev, args.state_dir)
        try:
            running = drv.get_running_config()
        finally:
            drv.close()
        print(f"### {dev.name}")
        for f in audit_mod.run_audit(running, rules):
            print(f"  [{'PASS' if f.ok else 'FAIL'}] {f.rule} ({f.detail})")
            failed += 0 if f.ok else 1
    print(f"\n{failed} failed check(s)")
    return 1 if failed else 0


def cmd_backup(args):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for dev in _devices(args):
        drv = get_driver(dev, args.state_dir)
        try:
            text = drv.get_running_config()
        finally:
            drv.close()
        target = out / f"{dev.name}-{stamp}.cfg"
        target.write_text(text if text.endswith("\n") else text + "\n")
        print(f"saved {target}")
    return 0


def cmd_push(args):
    refused = 0
    for dev in _devices(args):
        desired = render_config(dev, args.templates, dev.template)
        drv = get_driver(dev, args.state_dir)
        try:
            running = drv.get_running_config()
            cmds = []
            if args.prune:
                cmds += configtools.removal_commands(desired, running)
            cmds += configtools.to_commands(configtools.missing_lines(desired, running))
            if not cmds:
                print(f"{dev.name}: already in sync")
                continue
            print(f"{dev.name}: {len(cmds)} command(s)")
            if args.apply and dev.read_only:
                print(f"{dev.name}: read_only device, nothing sent")
                refused += 1
                continue
            for c in cmds:
                print(f"  + {c}")
            if args.apply:
                drv.send_commands(cmds)
                drv.save()
                print(f"{dev.name}: applied and saved")
            else:
                print(f"{dev.name}: dry run, nothing sent (use --apply)")
        finally:
            drv.close()
    return 1 if refused else 0


def cmd_validate(args):
    from .validate import validate
    results = validate(_devices(args), get_driver, args.state_dir, wait=args.wait)
    for c in results:
        print(f"[{'PASS' if c.ok else 'FAIL'}] {c.device}: {c.name} ({c.detail})")
    bad = sum(not c.ok for c in results)
    print(f"\n{bad} failed check(s)")
    return 1 if bad else 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return {"render": cmd_render, "diff": cmd_diff, "audit": cmd_audit, "validate": cmd_validate,
                "backup": cmd_backup, "push": cmd_push}[args.cmd](args)
    except Exception as e:  # noqa: BLE001  (netmiko raises its own exception types)
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
