"""Stress test A (node failure) + B (concurrent writes), driven from outside the app.

Prereqs: cluster up (docker compose up -d), API running (uvicorn app.main:app --port 8000).

  python scripts/node_failure_test.py --duration 60 --kill-at 20 --restart-at 40 --victim roach2
  python scripts/node_failure_test.py --duration 20 --no-chaos          # concurrency only

What it does: N client threads send transfers (each with an Idempotency-Key). If a request errors
or times out, the CLIENT re-sends the SAME key (idempotent replay). Meanwhile a container is
stopped and restarted. Afterwards it checks, directly in the database:
  * total money is unchanged             * no negative balances
  * one transfers row per key (no duplicates)   * every acknowledged transfer exists in the DB
Output: a per-second timeline and a JSON summary in docs/results/.
"""
import argparse, collections, json, os, random, subprocess, threading, time, uuid
import psycopg, requests

ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://localhost:8000")
ap.add_argument("--db", default=os.getenv("DATABASE_URL", "postgresql://root@localhost:26257/bank?sslmode=disable"))
ap.add_argument("--clients", type=int, default=20)
ap.add_argument("--accounts", type=int, default=20)
ap.add_argument("--duration", type=int, default=60)
ap.add_argument("--kill-at", type=int, default=20)
ap.add_argument("--restart-at", type=int, default=40)
ap.add_argument("--victim", default="roach2")
ap.add_argument("--no-chaos", action="store_true")
ap.add_argument("--out", default="docs/results/node_failure_result.json")
args = ap.parse_args()

S = requests.Session()
def post(path, **kw): return S.post(args.api + path, timeout=8, **kw)

# ---- setup: fresh accounts for this run (so the invariant check is exact) -------------------
tag = uuid.uuid4().hex[:8]
accts = []
for i in range(args.accounts):
    c = post("/customers", json={"name": f"nf{i}", "email": f"nf-{tag}-{i}@t.test"}).json()
    accts.append(post("/accounts", json={"customer_id": c["id"], "initial_balance": "10000"}).json()["id"])
START_TOTAL = 10000 * args.accounts

lock = threading.Lock()
timeline = collections.defaultdict(lambda: collections.Counter())
acked, gave_up, replays_needed = [], [], [0]
t0 = time.time(); stop = threading.Event()

def client(n):
    s = requests.Session()
    while not stop.is_set():
        src, dst = random.sample(accts, 2)
        key = f"nf-{tag}-{uuid.uuid4()}"
        body = {"from_account": src, "to_account": dst, "amount": str(random.randint(1, 20))}
        for attempt in range(1, 8):              # idempotent REPLAY: same key every time
            sec = int(time.time() - t0)
            try:
                r = s.post(args.api + "/transfers", json=body, headers={"Idempotency-Key": key}, timeout=8)
                if r.status_code == 200:
                    with lock:
                        timeline[sec]["ok"] += 1; acked.append(key)
                        if attempt > 1: replays_needed[0] += 1
                    break
                if r.status_code in (409, 422, 404):      # definite business answer
                    with lock: timeline[sec]["business_refusal"] += 1
                    break
                with lock: timeline[sec][f"http_{r.status_code}"] += 1
            except requests.RequestException as e:
                with lock: timeline[sec]["client_error"] += 1
            time.sleep(min(2, 0.2 * attempt))
        else:
            with lock: gave_up.append(key)

def docker(cmd):
    container_name = f"bank-project-{args.victim}-1"

    print(
        f"[t={time.time()-t0:5.1f}s] docker {cmd} {container_name}",
        flush=True
    )

    r = subprocess.run(
        ["docker", cmd, container_name],
        capture_output=True,
        text=True
    )

    if r.returncode:
        print("docker error:", r.stderr)
    else:
        print(r.stdout.strip() or "Success", flush=True)

threads = [threading.Thread(target=client, args=(i,), daemon=True) for i in range(args.clients)]
[t.start() for t in threads]
events = []
while time.time() - t0 < args.duration:
    el = time.time() - t0
    if not args.no_chaos:
        if el >= args.kill_at and not any(e[1] == "stop" for e in events): docker("stop"); events.append((round(el, 1), "stop"))
        if el >= args.restart_at and not any(e[1] == "start" for e in events): docker("start"); events.append((round(el, 1), "start"))
    time.sleep(0.5)
stop.set(); [t.join(timeout=30) for t in threads]
if not args.no_chaos and not any(e[1] == "start" for e in events): docker("start")

# ---- verification straight from the database ------------------------------------------------
time.sleep(3)
with psycopg.connect(args.db, connect_timeout=10) as c:
    ids = tuple(accts)
    total, neg = c.execute("SELECT sum(balance), count(*) FILTER (WHERE balance<0) FROM accounts WHERE id = ANY(%s)", (list(accts),)).fetchone()
    n, nd = c.execute("SELECT count(*), count(DISTINCT idempotency_key) FROM transfers WHERE idempotency_key LIKE %s", (f"nf-{tag}-%",)).fetchone()
    keys = {r[0] for r in c.execute("SELECT idempotency_key FROM transfers WHERE idempotency_key LIKE %s", (f"nf-{tag}-%",))}
missing = [k for k in acked if k not in keys]
summary = {
    "events": events, "clients": args.clients, "duration_s": args.duration,
    "acknowledged_transfers": len(set(acked)), "transfers_in_db": n, "distinct_keys_in_db": nd,
    "acked_but_missing_in_db": len(missing), "gave_up_after_retries": len(gave_up),
    "requests_needing_replay_that_then_succeeded": replays_needed[0],
    "total_money_start": START_TOTAL, "total_money_end": int(total), "negative_balances": neg,
    "PASS_money_conserved": int(total) == START_TOTAL, "PASS_no_duplicates": n == nd,
    "PASS_no_lost_acked": not missing, "PASS_no_negative": neg == 0,
}
print("\nsec  " + "  ".join(sorted({k for v in timeline.values() for k in v})))
for sec in sorted(timeline): print(f"{sec:3d}  {dict(timeline[sec])}")
print(json.dumps(summary, indent=1))
os.makedirs(os.path.dirname(args.out), exist_ok=True)
json.dump({"summary": summary, "timeline": {k: dict(v) for k, v in timeline.items()}}, open(args.out, "w"), indent=1)
