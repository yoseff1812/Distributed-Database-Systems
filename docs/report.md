---
title: "Distributed Banking Transfer System on CockroachDB"
subtitle: "Distributed Database Systems - Fall 2026 - Final Project Report"
---
**Team:** _<names, IDs>_  **Course:** Distributed Database Systems, Dr. Hatem  **Date:** _<submission date>_

> Labels used: **[VERIFIED-PG]** = executed on PostgreSQL 16 stand-in; **[TO RUN]** = must be executed on the Docker/CockroachDB cluster and filled in; **[DESIGN]** = explanation, not an experiment. Nothing marked [TO RUN] has been measured.

## 1. Introduction
We built a simple banking transfer service on a 3-node CockroachDB cluster to study how a distributed SQL database keeps data consistent and available under concurrency and failures.

## 2. Project Objectives
Schema suited to a distributed database; 3-node cluster; retry on failed serialization; idempotent sends; connection failover; load test with node utilisation; node-failure and concurrent-insert stress tests (assignment PDF).

## 3. Selected Application
Simple banking transfer system: customers, accounts, atomic transfers, balance and history queries (REST API, no UI).

## 4. System Architecture
![Architecture](architecture.png)
FastAPI + psycopg3 connection pool -> HAProxy (TCP, health-checked) -> three CockroachDB nodes (Raft consensus, replication factor 3).

## 5. Technology Stack
CockroachDB v23.1.30, Docker Compose, HAProxy 2.8, Python 3.12, psycopg 3 + psycopg_pool, FastAPI/uvicorn, Locust, pytest.

## 6. Database Schema
See `db/schema.sql` (customers, accounts, transfers). Money is DECIMAL(18,2); constraints enforce non-negative balances, positive amounts, no self-transfer, valid references, unique email and unique idempotency key. _[Paste final schema here]_

## 7. ERD
![ERD](erd.png)
Customer 1-N Account; Account 1-N Transfer (as sender) and 1-N Transfer (as receiver). The original ERDPlus diagram lacked `request_hash`, so it was redrawn.

## 8. Distributed Database Design [DESIGN + TO RUN]
* **UUID keys**: random, so inserts spread over the key space instead of appending to the end of one range (hotspot avoided).
* **Replication**: RF=3 means each range is replicated on all 3 nodes; a write needs 2 of 3 replicas (Raft quorum).
* **Leaseholders**: one replica per range serves reads/leads writes. Small tables occupy a single range, so leaseholders can be concentrated on one node. _[TO RUN: paste `SHOW RANGES` output and explain what it shows; optionally after SPLIT/SCATTER]_
* **Remaining hotspots**: a very popular account row is updated by every transfer touching it; contention shows up as `40001` retries.

## 9. CockroachDB Cluster Configuration
`docker-compose.yml`: three nodes with persistent volumes and SQL health checks, a one-shot `init` job (`cockroach init` once, tolerant of "already initialized"), schema+seed loading, HAProxy started only after init succeeds. `--insecure` is a local-dev choice only. _[TO RUN: screenshot of `docker compose ps`, DB Console node list showing 3 live nodes, restart persistence check]_

## 10. Transactions and ACID [DESIGN]
Atomicity: debit, credit and transfer record in one transaction. Consistency: CHECK/FK/UNIQUE constraints + conditional debit. Isolation: CockroachDB's only level is SERIALIZABLE (aborts with 40001 instead of allowing anomalies). Durability: committed writes are replicated by Raft to a quorum and fsynced.

## 11. Serialization Retry
Implementation: `run_transaction` re-runs the whole transaction on SQLSTATE 40001 with exponential backoff + jitter; other errors propagate. Tests: injected 40001 is retried and succeeds; exhaustion raises a clear error; unrelated errors are not retried **[VERIFIED-PG]**. _[TO RUN: count of real retries on CockroachDB under load]_
Finding during development **[VERIFIED-PG]**: the first version produced `deadlock detected` under concurrency (a PostgreSQL-specific effect of foreign-key locks) and misclassified it as a connection failure. Fixed by locking accounts first in a fixed order and treating deadlock victims as retryable. CockroachDB does not raise this error, but the lock ordering also reduces contention there.

## 12. Idempotency
Key stored in `transfers.idempotency_key` (UNIQUE) inside the same transaction as the balance changes; `request_hash` detects same key with different payload (HTTP 409); repeats return the original transfer with `replayed=true`. Tests passed **[VERIFIED-PG]**: first request, identical repeat, 10 concurrent duplicates (exactly one execution), conflicting payload, response lost after commit. _[TO RUN on CockroachDB]_

## 13. Connection Failover
Three distinct mechanisms (serialization retry / connection retry / idempotent replay) - see README section 6. HAProxy only routes TCP; the application re-establishes connections and replays by key.
**[VERIFIED-PG] proxy experiment** (single PostgreSQL restarted during 30 s of load, 20 clients): throughput fell to 19 successes in the restart second, recovered the next second; 10 requests needed a client replay; afterwards 10,403 acknowledged = 10,403 rows = 10,403 distinct keys, total money unchanged, no negative balance (`docs/results/POSTGRES_PROXY_restart_during_load.json`). This is a total outage of one node, **not** a CockroachDB failover. _[TO RUN: real HAProxy failover]_

## 14. Load Testing [TO RUN]
Commands in README section 9. _[Table: users 50/100/200 -> total requests, failures, error rate, avg, median, p95, req/s, transfer success rate. Node table: SQL queries, leaseholders, replicas, CPU per node. Explain imbalance.]_ A 20-second smoke run on the PostgreSQL proxy only confirmed that the script works; its numbers are not reported.

## 15. Node Failure Stress Test [TO RUN]
Procedure: README section 8A. _[Timeline table from `node_failure_result.json`, observed errors, recovery time, final invariant checks, HAProxy stats screenshot, limitation: two nodes down = no quorum.]_

## 16. Concurrent Insertion Stress Test
**[VERIFIED-PG]** 20 clients, 15 s: 5,165 transfers, all unique, none lost, money conserved (`POSTGRES_PROXY_concurrent_writes.json`); `test_concurrent_inserts_no_loss_no_duplicates` (60 parallel customer+account creations) passed. _[TO RUN on CockroachDB]_

## 17. Results and Analysis
_[Fill after running on the cluster. Separate measured results from expectations.]_

## 18. Challenges and Solutions
Deadlock misclassification (section 11); pytest accidentally importing `scripts/node_failure_test.py` (fixed with `pytest.ini`); original compose used `sleep 5 ... || true` for init (replaced by retry loop that distinguishes "already initialized" from real errors); money must not pass through floats in the API (Decimal -> string).

## 19. Conclusion
_[Write after results.]_

## 20. References
CockroachDB transaction retry reference and example; psycopg 3 docs (transactions, errors); HAProxy 2.8 docs; Raft (raft.github.io).

## Appendix - Requirement traceability
| Requirement | Implementation | Test | Status |
|---|---|---|---|
| Schema + ERD | `db/schema.sql`, `docs/erd.png` | `tests/test_database.py` | Verified on PG; CockroachDB [TO RUN] |
| 3 nodes | `docker-compose.yml`, `scripts/init-cluster.sh` | `docker compose ps`, DB Console | Not verified |
| Retry on serialization failure | `transaction_retry.run_transaction` | `test_concurrency.py` (injected 40001) | Verified on PG |
| Idempotent sends | `transfers.py`, UNIQUE key, `request_hash` | `test_idempotency.py` | Verified on PG |
| Connection failover | HAProxy + `with_connection_retry` | `test_failover.py` (simulated), `node_failure_test.py` | Simulated + PG restart verified; real HAProxy/node kill not verified |
| Load test, all nodes used | `locustfile.py`, `node_metrics.py` | Locust run | Script runs; measurements not verified |
| Node-down stress test | `scripts/node_failure_test.py` | - | Not verified |
| Concurrent insertions | `test_concurrency.py`, `node_failure_test.py --no-chaos` | - | Verified on PG |
| GitHub repo, PDF report | this repo, `docs/report.md` | - | PDF export pending |
