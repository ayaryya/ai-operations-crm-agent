import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Set before importing application modules; never use the developer database.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-not-for-deployment-123456789"

os.environ["APP_ENV"] = "test"
os.environ.pop("RATE_LIMIT_REDIS_URL", None)

os.environ["MONITOR_TARGETS_JSON"] = (
    '{"crm":"http://crm.test/ready","n8n":"http://n8n.test/healthz","ollama":"http://ollama.test/api/tags"}'
)
