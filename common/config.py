"""Environment loading shared by every module."""
import os

from dotenv import load_dotenv

load_dotenv()
# Timestral checkpoints stall through the Xet transfer backend on some networks; plain HTTP works.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


USE_STUBS = _flag("USE_STUBS", False)

MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "")
MISTRAL_LARGE_MODEL = os.getenv("MISTRAL_LARGE_MODEL", "mistral-large-4-0")
MISTRAL_SMALL_MODEL = os.getenv("MISTRAL_SMALL_MODEL", "mistral-small-latest")

CLICKHOUSE_HOST = os.getenv("CLICKHOUSE_HOST", "")
CLICKHOUSE_PORT = int(os.getenv("CLICKHOUSE_PORT", "443"))
CLICKHOUSE_USER = os.getenv("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = os.getenv("CLICKHOUSE_PASSWORD", "")

LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_HOST = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")

PRIM_API_KEY = os.getenv("PRIM_API_KEY", "")
TIMESTRAL_MODEL = os.getenv("TIMESTRAL_MODEL", "mistralai/Timestral-28M")
