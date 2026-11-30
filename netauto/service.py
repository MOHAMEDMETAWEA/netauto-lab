"""Operations shared by the API: drift, compliance, push with history, rollback."""
import os
from pathlib import Path

from . import audit as audit_mod, configtools
from .drivers import get_driver
from .inventory import load_inventory, select
from .render import render_config
from .store import Store
from .validate import validate


class Service:
    def __init__(self, inventory, templates="templates", rules="inventory/compliance.yml",
                 db="netauto.db", state_dir=".mock"):
        self.inventory, self.templates, self.rules_path = inventory, templates, rules
        self.state_dir = state_dir
        self.store = Store(db)

    def devices(self, names=None):
        return select(load_inventory(self.inventory), names)

    def device(self, name):
        d = self.devices([name])
        if not d:
            raise KeyError(name)
        return d[0]

    def running(self, dev):
        drv = get_driver(dev, self.state_dir)
        try:
            return drv.get_running_config()
        finally:
            drv.close()

    def desired(self, dev):
        return render_config(dev, self.templates, dev.template)

    def drift(self, dev):
        try:
            running = self.running(dev)
        except Exception as e:
            return {"device": dev.name, "reachable": False, "in_sync": False, "diff": "", "error": str(e)[:300]}
        d = configtools.unified_diff(running, self.desired(dev), dev.name)
        return {"device": dev.name, "reachable": True, "in_sync": not d, "diff": d}

    def compliance(self, dev, record=True):
        rules = audit_mod.load_rules(self.rules_path)
        try:
            running = self.running(dev)
        except Exception as e:
            return {"device": dev.name, "reachable": False, "passed": 0, "failed": 0, "findings": [], "error": str(e)[:300]}
        f = audit_mod.run_audit(running, rules)
        out = [{"rule": x.rule, "ok": x.ok, "detail": x.detail} for x in f]
        passed = sum(x["ok"] for x in out)
        if record:
            self.store.add_compliance(dev.name, passed, len(out) - passed, out)
        return {"device": dev.name, "reachable": True, "passed": passed, "failed": len(out) - passed, "findings": out}

    def push(self, dev, apply=False, prune=True, actor="api", message=""):
        drv = get_driver(dev, self.state_dir)
        try:
            running = drv.get_running_config()
            desired = self.desired(dev)
            cmds = (configtools.removal_commands(desired, running) if prune else []) \
                + configtools.to_commands(configtools.missing_lines(desired, running))
            diff = configtools.unified_diff(running, desired, dev.name)
            if not cmds:
                return {"device": dev.name, "status": "in_sync", "commands": [], "diff": ""}
            if not apply:
                return {"device": dev.name, "status": "dry_run", "commands": cmds, "diff": diff}
            if dev.read_only:
                raise RuntimeError(f"{dev.name} is read_only")
            before = self.store.add_snapshot(dev.name, running, "before change")
            cid = self.store.add_change(dev.name, actor, "applying", diff, cmds, before=before, message=message)
            try:
                drv.send_commands(cmds)
                drv.save()
            except Exception as e:
                self.store.update_change(cid, status="failed", message=f"{message} {e}"[:500])
                return {"device": dev.name, "status": "failed", "change_id": cid, "error": str(e)[:300],
                        "commands": cmds, "diff": diff}
            after = self.store.add_snapshot(dev.name, drv.get_running_config(), "after change")
            self.store.update_change(cid, status="applied", after_snapshot=after)
            return {"device": dev.name, "status": "applied", "change_id": cid, "commands": cmds, "diff": diff}
        finally:
            drv.close()

    def rollback(self, change_id, actor="api"):
        """Restore the device to the snapshot taken before a change (pushes it with prune)."""
        ch = self.store.change(change_id)
        if not ch or ch["before_snapshot"] is None:
            raise KeyError(f"change {change_id} has no snapshot to roll back to")
        dev = self.device(ch["device"])
        target = self.store.snapshot(ch["before_snapshot"])["config"]
        drv = get_driver(dev, self.state_dir)
        try:
            running = drv.get_running_config()
            cmds = configtools.removal_commands(target, running) + \
                configtools.to_commands(configtools.missing_lines(target, running))
            diff = configtools.unified_diff(running, target, dev.name)
            if not cmds:
                return {"device": dev.name, "status": "in_sync", "commands": []}
            before = self.store.add_snapshot(dev.name, running, "before rollback")
            cid = self.store.add_change(dev.name, actor, "applying", diff, cmds, before=before,
                                        rollback_of=change_id, message=f"rollback of change {change_id}")
            try:
                drv.send_commands(cmds)
                drv.save()
            except Exception as e:
                self.store.update_change(cid, status="failed", message=str(e)[:500])
                return {"device": dev.name, "status": "failed", "change_id": cid, "error": str(e)[:300]}
            after = self.store.add_snapshot(dev.name, drv.get_running_config(), "after rollback")
            self.store.update_change(cid, status="applied", after_snapshot=after)
            return {"device": dev.name, "status": "applied", "change_id": cid, "commands": cmds, "diff": diff}
        finally:
            drv.close()

    def validate(self, wait=0):
        return [c.as_dict() for c in validate(self.devices(), get_driver, self.state_dir, wait=wait)]

    def backup(self, dev):
        return self.store.add_snapshot(dev.name, self.running(dev), "backup")

    def inventory_view(self):
        out = []
        for d in self.devices():
            dr = self.drift(d)
            out.append({"name": d.name, "driver": d.driver, "platform": d.platform, "host": d.host,
                        "reachable": dr["reachable"], "in_sync": dr["in_sync"], "read_only": d.read_only})
        return out

    def metrics(self):
        lines = ["# HELP netauto_device_up Device answered a config read (1) or not (0)",
                 "# TYPE netauto_device_up gauge",
                 "# HELP netauto_device_in_sync Running config matches desired (1) or has drift (0)",
                 "# TYPE netauto_device_in_sync gauge",
                 "# HELP netauto_compliance_failed_rules Failed compliance rules",
                 "# TYPE netauto_compliance_failed_rules gauge",
                 "# HELP netauto_validation_check_ok Post-change check result (1 ok, 0 failed)",
                 "# TYPE netauto_validation_check_ok gauge",
                 "# HELP netauto_changes_total Applied or failed changes recorded",
                 "# TYPE netauto_changes_total counter"]
        for d in self.devices():
            dr, co = self.drift(d), self.compliance(d, record=False)
            lines += [f'netauto_device_up{{device="{d.name}"}} {int(dr["reachable"])}',
                      f'netauto_device_in_sync{{device="{d.name}"}} {int(dr["in_sync"])}',
                      f'netauto_compliance_failed_rules{{device="{d.name}"}} {co["failed"]}']
        for c in self.validate():
            lines.append(f'netauto_validation_check_ok{{device="{c["device"]}",check="{c["name"]}"}} {int(c["ok"])}')
        for status in ("applied", "failed"):
            n = self.store.db.execute("SELECT count(*) FROM changes WHERE status=?", (status,)).fetchone()[0]
            lines.append(f'netauto_changes_total{{status="{status}"}} {n}')
        return "\n".join(lines) + "\n"


def from_env():
    return Service(os.environ.get("NETAUTO_INVENTORY", "inventory/devices.yml"),
                   os.environ.get("NETAUTO_TEMPLATES", "templates"),
                   os.environ.get("NETAUTO_RULES", "inventory/compliance.yml"),
                   os.environ.get("NETAUTO_DB", "netauto.db"),
                   os.environ.get("NETAUTO_STATE_DIR", ".mock"))
