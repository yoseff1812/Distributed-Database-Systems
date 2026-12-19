"""End-to-end through the FastAPI layer (HTTP -> app -> DB)."""
import uuid
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_full_flow_over_http():
    c = client.post("/customers", json={"name": "A", "email": "api1@x.com"}); assert c.status_code == 201
    d = client.post("/customers", json={"name": "B", "email": "api2@x.com"})
    a = client.post("/accounts", json={"customer_id": c.json()["id"], "initial_balance": "100.10"}).json()
    b = client.post("/accounts", json={"customer_id": d.json()["id"]}).json()
    assert a["balance"] == "100.10"                              # money stays an exact string
    h = {"Idempotency-Key": "http-1"}
    body = {"from_account": a["id"], "to_account": b["id"], "amount": "0.10"}
    r1 = client.post("/transfers", json=body, headers=h); r2 = client.post("/transfers", json=body, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"] and r2.json()["replayed"] is True
    assert client.get(f"/accounts/{a['id']}").json()["balance"] == "100.00"
    assert client.post("/transfers", json={**body, "amount": "5"}, headers=h).status_code == 409
    assert client.post("/transfers", json={**body, "amount": "99999"}, headers={"Idempotency-Key": "x2"}).status_code == 409
    assert client.get("/transfers/http-1").json()["status"] == "COMPLETED"
    assert client.get("/transfers/nope").status_code == 404
    assert len(client.get(f"/accounts/{a['id']}/transfers").json()) == 1
    assert len(client.get(f"/customers/{c.json()['id']}/accounts").json()) == 1
    assert client.get(f"/accounts/{uuid.uuid4()}").status_code == 404
    assert client.post("/transfers", json=body).status_code == 422   # missing Idempotency-Key
