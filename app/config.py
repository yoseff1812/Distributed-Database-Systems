import os

# Always go through HAProxy (port 26257), never directly to one node.
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://root@localhost:26257/bank?sslmode=disable")

SERIALIZATION_MAX_RETRIES = int(os.getenv("SERIALIZATION_MAX_RETRIES", "8"))   # mechanism 1
CONNECTION_MAX_RETRIES    = int(os.getenv("CONNECTION_MAX_RETRIES", "6"))      # mechanism 2 / 3
BACKOFF_BASE_SECONDS      = float(os.getenv("BACKOFF_BASE_SECONDS", "0.05"))
BACKOFF_MAX_SECONDS       = float(os.getenv("BACKOFF_MAX_SECONDS", "2.0"))
POOL_MIN_SIZE             = int(os.getenv("POOL_MIN_SIZE", "4"))
POOL_MAX_SIZE             = int(os.getenv("POOL_MAX_SIZE", "20"))
POOL_TIMEOUT_SECONDS      = float(os.getenv("POOL_TIMEOUT_SECONDS", "5"))
CONNECT_TIMEOUT_SECONDS   = int(os.getenv("CONNECT_TIMEOUT_SECONDS", "3"))
