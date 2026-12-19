"""Locust load test for the banking REST API.

  locust -f load_testing/locustfile.py --headless -u 50 -r 10 -t 60s \
         --host http://localhost:8000 --csv docs/results/load_50

Business outcome 409 'InsufficientFunds' is a CORRECT answer (the system refused to overdraw),
so it is counted as a success of the request but tallied separately in the report.
"""
import random
import uuid
from locust import HttpUser, task, between, events

ACCOUNTS: list[str] = []        # shared pool so transfers cross users (creates real contention)


class BankUser(HttpUser):
    wait_time = between(0.05, 0.3)

    def on_start(self):
        self.mine = []
        for _ in range(2):
            self.mine.append(self._new_account(initial="100000"))
        ACCOUNTS.extend(self.mine)

    def _new_account(self, initial="1000"):
        c = self.client.post("/customers", name="POST /customers",
                             json={"name": "load", "email": f"{uuid.uuid4().hex}@load.test"})
        a = self.client.post("/accounts", name="POST /accounts",
                             json={"customer_id": c.json()["id"], "initial_balance": initial})
        return a.json()["id"]

    @task(6)
    def transfer(self):
        src = random.choice(self.mine)
        dst = random.choice(ACCOUNTS)
        if src == dst:
            return
        key = str(uuid.uuid4())
        with self.client.post("/transfers", name="POST /transfers", catch_response=True,
                              headers={"Idempotency-Key": key},
                              json={"from_account": src, "to_account": dst,
                                    "amount": str(random.randint(1, 50))}) as r:
            if r.status_code == 200 or (r.status_code == 409 and "InsufficientFunds" in r.text):
                r.success()
            else:
                r.failure(f"{r.status_code} {r.text[:120]}")

    @task(5)
    def balance(self):
        self.client.get(f"/accounts/{random.choice(self.mine)}", name="GET /accounts/{id}")

    @task(3)
    def history(self):
        self.client.get(f"/accounts/{random.choice(self.mine)}/transfers?limit=20",
                        name="GET /accounts/{id}/transfers")

    @task(1)
    def create_customer_and_account(self):
        self._new_account()
