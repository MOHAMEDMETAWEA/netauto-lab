"""FastAPI service. Run: NETAUTO_INVENTORY=inventory/frr-local.yml uvicorn netauto.api:app

Writes (apply, rollback) need the X-API-Key header when NETAUTO_API_KEY is set.
Push is a dry run unless apply=true is sent explicitly.
"""
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from .service import Service, from_env

WEB = Path(__file__).parent / "web"


class PushBody(BaseModel):
    apply: bool = False
    prune: bool = True
    message: str = ""


def create_app(svc=None):
    svc = svc or from_env()
    app = FastAPI(title="netauto", version="0.2.0")

    def auth(x_api_key: str = Header(default="")):
        key = os.environ.get("NETAUTO_API_KEY")
        if key and x_api_key != key:
            raise HTTPException(401, "bad or missing X-API-Key")

    def dev(name):
        try:
            return svc.device(name)
        except KeyError:
            raise HTTPException(404, f"unknown device {name}")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html")

    @app.get("/devices")
    def devices():
        return svc.inventory_view()

    @app.get("/devices/{name}/config")
    def config(name: str):
        return PlainTextResponse(svc.running(dev(name)))

    @app.get("/devices/{name}/desired")
    def desired(name: str):
        return PlainTextResponse(svc.desired(dev(name)))

    @app.get("/devices/{name}/drift")
    def drift(name: str):
        return svc.drift(dev(name))

    @app.get("/devices/{name}/compliance")
    def compliance(name: str):
        return svc.compliance(dev(name))

    @app.post("/devices/{name}/push", dependencies=[Depends(auth)])
    def push(name: str, body: PushBody = PushBody()):
        return svc.push(dev(name), body.apply, body.prune, actor="api", message=body.message)

    @app.post("/devices/{name}/backup", dependencies=[Depends(auth)])
    def backup(name: str):
        return {"snapshot_id": svc.backup(dev(name))}

    @app.get("/changes")
    def changes(device: str | None = None):
        return svc.store.changes(device)

    @app.get("/changes/{cid}")
    def change(cid: int):
        c = svc.store.change(cid)
        if not c:
            raise HTTPException(404, "no such change")
        return c

    @app.post("/changes/{cid}/rollback", dependencies=[Depends(auth)])
    def rollback(cid: int):
        try:
            return svc.rollback(cid)
        except KeyError as e:
            raise HTTPException(404, str(e))

    @app.get("/snapshots")
    def snapshots(device: str | None = None):
        return svc.store.snapshots(device)

    @app.get("/compliance/history")
    def comp_hist(device: str | None = None):
        return svc.store.compliance_history(device)

    @app.get("/validate")
    def validate(wait: int = 0):
        return svc.validate(wait=min(wait, 60))

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics():
        return svc.metrics()

    return app


def __getattr__(name):  # lazy, so importing this module needs no inventory
    if name == "app":
        return create_app()
    raise AttributeError(name)
