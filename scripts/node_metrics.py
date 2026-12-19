"""Compare CockroachDB nodes. Scrapes each node's Prometheus endpoint (/_status/vars).

  python scripts/node_metrics.py snapshot > before.json
  ... run load ...
  python scripts/node_metrics.py snapshot > after.json
  python scripts/node_metrics.py diff before.json after.json

Node HTTP ports on the host: 8080 / 8081 / 8082 (see docker-compose.yml).
Metric names are those of CockroachDB v23.1; any that are missing are reported, not guessed.
"""
import json, re, sys, urllib.request

NODES = {"roach1": 8080, "roach2": 8081, "roach3": 8082}
METRICS = ["sql_query_count", "sql_txn_commit_count", "sql_txn_abort_count", "sql_conns",
           "sql_select_count", "sql_insert_count", "sql_update_count",
           "replicas", "replicas_leaders", "leases_transfers_success", "sys_cpu_combined_percent_normalized"]


def scrape(port):
    text = urllib.request.urlopen(f"http://localhost:{port}/_status/vars", timeout=5).read().decode()
    out = {}
    for m in METRICS:
        mm = re.search(rf"^{m}(?:{{[^}}]*}})? ([0-9.eE+-]+)$", text, re.M)
        out[m] = float(mm.group(1)) if mm else None
    # leaseholders: gauge named `replicas_leaseholders`
    mm = re.search(r"^replicas_leaseholders(?:{[^}]*})? ([0-9.eE+-]+)$", text, re.M)
    out["replicas_leaseholders"] = float(mm.group(1)) if mm else None
    return out


def snapshot():
    res = {}
    for n, p in NODES.items():
        try:
            res[n] = scrape(p)
        except Exception as e:
            res[n] = {"error": str(e)}
    return res


if __name__ == "__main__":
    if sys.argv[1] == "snapshot":
        print(json.dumps(snapshot(), indent=1))
    else:
        a, b = (json.load(open(f)) for f in sys.argv[2:4])
        names = sorted({m for n in b.values() for m in n if m != "error"})
        print(f"{'metric':42}" + "".join(f"{n:>14}" for n in NODES))
        for m in names:
            row = []
            for n in NODES:
                x, y = a.get(n, {}).get(m), b.get(n, {}).get(m)
                row.append("n/a" if x is None or y is None else (f"{y - x:,.0f}" if m.endswith("count") else f"{y:,.1f}"))
            print(f"{m:42}" + "".join(f"{v:>14}" for v in row))
        print("\n(*_count columns = delta during the test; gauges = value at end)")
