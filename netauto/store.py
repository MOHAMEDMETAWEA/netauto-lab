"""SQLite store: config snapshots, change history, compliance history. Stdlib only."""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots(
  id INTEGER PRIMARY KEY, device TEXT NOT NULL, ts REAL NOT NULL, sha TEXT NOT NULL,
  config TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes(
  id INTEGER PRIMARY KEY, device TEXT NOT NULL, ts REAL NOT NULL, actor TEXT NOT NULL,
  status TEXT NOT NULL, diff TEXT NOT NULL, commands TEXT NOT NULL,
  before_snapshot INTEGER, after_snapshot INTEGER, rollback_of INTEGER, message TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS compliance(
  id INTEGER PRIMARY KEY, device TEXT NOT NULL, ts REAL NOT NULL, passed INTEGER NOT NULL,
  failed INTEGER NOT NULL, detail TEXT NOT NULL);
"""


class Store:
    def __init__(self, path="netauto.db"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _rows(self, sql, *a):
        return [dict(r) for r in self.db.execute(sql, a)]

    def add_snapshot(self, device, config, reason):
        sha = hashlib.sha256(config.encode()).hexdigest()[:12]
        cur = self.db.execute("INSERT INTO snapshots(device,ts,sha,config,reason) VALUES(?,?,?,?,?)",
                              (device, time.time(), sha, config, reason))
        self.db.commit()
        return cur.lastrowid

    def snapshot(self, sid):
        r = self._rows("SELECT * FROM snapshots WHERE id=?", sid)
        return r[0] if r else None

    def snapshots(self, device=None, limit=50):
        q = "SELECT id,device,ts,sha,reason FROM snapshots"
        if device:
            return self._rows(q + " WHERE device=? ORDER BY id DESC LIMIT ?", device, limit)
        return self._rows(q + " ORDER BY id DESC LIMIT ?", limit)

    def add_change(self, device, actor, status, diff, commands, before=None, after=None,
                   rollback_of=None, message=""):
        cur = self.db.execute(
            "INSERT INTO changes(device,ts,actor,status,diff,commands,before_snapshot,after_snapshot,rollback_of,message)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (device, time.time(), actor, status, diff, json.dumps(commands), before, after, rollback_of, message))
        self.db.commit()
        return cur.lastrowid

    def update_change(self, cid, **fields):
        for k, v in fields.items():
            self.db.execute(f"UPDATE changes SET {k}=? WHERE id=?", (v, cid))
        self.db.commit()

    def change(self, cid):
        r = self._rows("SELECT * FROM changes WHERE id=?", cid)
        if r:
            r[0]["commands"] = json.loads(r[0]["commands"])
        return r[0] if r else None

    def changes(self, device=None, limit=50):
        q = "SELECT id,device,ts,actor,status,rollback_of,message,before_snapshot,after_snapshot FROM changes"
        if device:
            return self._rows(q + " WHERE device=? ORDER BY id DESC LIMIT ?", device, limit)
        return self._rows(q + " ORDER BY id DESC LIMIT ?", limit)

    def add_compliance(self, device, passed, failed, detail):
        self.db.execute("INSERT INTO compliance(device,ts,passed,failed,detail) VALUES(?,?,?,?,?)",
                        (device, time.time(), passed, failed, json.dumps(detail)))
        self.db.commit()

    def compliance_history(self, device=None, limit=50):
        q = "SELECT id,device,ts,passed,failed FROM compliance"
        if device:
            return self._rows(q + " WHERE device=? ORDER BY id DESC LIMIT ?", device, limit)
        return self._rows(q + " ORDER BY id DESC LIMIT ?", limit)
