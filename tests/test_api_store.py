from fastapi.testclient import TestClient

from netauto.api import create_app
from netauto.service import Service
from netauto.store import Store


def make(tmp_path):
    svc = Service("inventory/devices.yml", "templates", "inventory/compliance.yml",
                  str(tmp_path / "t.db"), str(tmp_path / "state"))
    return svc, TestClient(create_app(svc))


def test_store_snapshot_and_change_roundtrip():
    s = Store(":memory:")
    a = s.add_snapshot("r1", "hostname r1\n", "t")
    cid = s.add_change("r1", "me", "applied", "d", ["x"], before=a)
    assert s.snapshot(a)["config"] == "hostname r1\n"
    assert s.change(cid)["commands"] == ["x"]
    assert s.changes("r1")[0]["id"] == cid


def test_api_health_devices_drift(tmp_path):
    _, c = make(tmp_path)
    assert c.get("/health").json() == {"status": "ok"}
    devs = c.get("/devices").json()
    assert {d["name"] for d in devs} == {"r1", "r2"}
    assert c.get("/devices/r1/drift").json()["in_sync"] is False
    assert c.get("/devices/nope/drift").status_code == 404


def test_push_is_dry_run_by_default(tmp_path):
    _, c = make(tmp_path)
    r = c.post("/devices/r1/push", json={}).json()
    assert r["status"] == "dry_run" and r["commands"]
    assert c.get("/changes").json() == []
    assert c.get("/devices/r1/drift").json()["in_sync"] is False


def test_apply_then_rollback(tmp_path):
    _, c = make(tmp_path)
    r = c.post("/devices/r1/push", json={"apply": True, "message": "t"}).json()
    assert r["status"] == "applied"
    assert c.get("/devices/r1/drift").json()["in_sync"] is True
    rb = c.post(f"/changes/{r['change_id']}/rollback").json()
    assert rb["status"] == "applied"
    assert c.get("/devices/r1/drift").json()["in_sync"] is False
    hist = c.get("/changes").json()
    assert [h["rollback_of"] for h in hist][0] == r["change_id"]


def test_write_needs_api_key_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("NETAUTO_API_KEY", "s3cret")
    _, c = make(tmp_path)
    assert c.post("/devices/r1/push", json={"apply": True}).status_code == 401
    ok = c.post("/devices/r1/push", json={"apply": True}, headers={"X-API-Key": "s3cret"})
    assert ok.status_code == 200
    assert c.get("/devices").status_code == 200   # reads stay open


def test_metrics_and_dashboard(tmp_path):
    _, c = make(tmp_path)
    m = c.get("/metrics").text
    assert 'netauto_device_in_sync{device="r1"} 0' in m
    assert "netauto_changes_total" in m
    assert "<title>netauto" in c.get("/").text


def test_compliance_is_recorded(tmp_path):
    svc, c = make(tmp_path)
    c.get("/devices/r1/compliance")
    assert len(c.get("/compliance/history").json()) == 1
