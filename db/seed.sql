-- Demo data. Only inserts when the customers table is empty so re-running is safe.
INSERT INTO customers (name, email)
SELECT 'User ' || i, 'user' || i || '@test.com'
FROM generate_series(1, 100) AS i
WHERE NOT EXISTS (SELECT 1 FROM customers);

INSERT INTO accounts (customer_id, balance, currency)
SELECT id, 10000, 'EGP' FROM customers
WHERE NOT EXISTS (SELECT 1 FROM accounts);
