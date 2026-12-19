-- Run:  docker compose exec roach1 ./cockroach sql --insecure --database=bank -f /scripts/check_distribution.sql
-- Shows where the data physically lives. Do not assume it is evenly spread: small tables = 1 range.
SELECT node_id, address, is_live FROM crdb_internal.gossip_nodes;
SHOW RANGES FROM TABLE customers;
SHOW RANGES FROM TABLE accounts;
SHOW RANGES FROM TABLE transfers;
-- Optional, to demonstrate spreading data (see README "Data distribution"):
--   ALTER TABLE accounts SPLIT AT SELECT gen_random_uuid() FROM generate_series(1, 8);
--   ALTER TABLE accounts SCATTER;
