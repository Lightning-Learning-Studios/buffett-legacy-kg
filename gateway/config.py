"""Environment-backed configuration for the Buffett Legacy Open KG gateway.

Every setting has a safe default. The legal switches (early years, text caps) default to the
strictest value, and the tests pin those defaults.
"""
from __future__ import annotations

import os
from pathlib import Path

GATEWAY_VERSION = "0.1.0"
# The public schema version. It changes when a field or tool changes meaning, not when the data changes.
SCHEMA_VERSION = "2026-12-04"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> list[str]:
    return [value.strip() for value in os.getenv(name, default).split(",") if value.strip()]


ROOT = Path(__file__).resolve().parents[1]

# --- The graph (Neo4j) -------------------------------------------------------------------------
# The retrieval code reads NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD and NEO4J_DATABASE itself.
NEO4J_URI = os.getenv("NEO4J_URI", "")

# --- The open release: the only source of text the gateway may say in its own voice -----------
# A folder that holds the release's data/ files (nodes, passages, documents, metrics, measurements).
# Every label, summary, section heading and measurement note the gateway returns comes from here.
DATA_DIR = Path(os.getenv("BUFFETT_KG_DATA_DIR", str(ROOT / "data")))

# --- Legal switches -------------------------------------------------------------------------
# Partnership-era items (1957 to 1970) and the early-years notes. Off unless a person turns it on
# after the sign-off that oracle_kg.open_release asks for. Even on, the gateway never points to or
# excerpts a Partnership letter: it lets through only our own-words notes about those years.
EARLY_YEARS_ENABLED = _bool("BUFFETT_KG_EARLY_YEARS", False)
PARTNERSHIP_FIRST_YEAR = 1957
PARTNERSHIP_LAST_YEAR = 1970
# A public excerpt is at most this many words (the buffett_excerpts table enforces the same cap).
EXCERPT_MAX_WORDS = 90
# Excerpt words in one answer, all excerpts together.
ANSWER_EXCERPT_WORDS = max(0, min(_int("BUFFETT_KG_ANSWER_EXCERPT_WORDS", 450), 900))
# Characters in one tool answer, as JSON. Lists are cut from the end to fit (Yochai's plugin cap).
ANSWER_MAX_CHARS = max(2000, min(_int("BUFFETT_KG_ANSWER_MAX_CHARS", 16000), 60000))
CONTACT = "hello@lightningstudios.ai"

# --- Query embeddings (DeepInfra BGE-M3, the model the graph was embedded with) ---------------
# The retrieval code reads DEEPINFRA_API_KEY itself. Without it, search runs on names and keywords.

# --- Result bounds --------------------------------------------------------------------------
DEFAULT_LIMIT = _int("GATEWAY_DEFAULT_LIMIT", 6)
MAX_LIMIT = _int("GATEWAY_MAX_LIMIT", 12)
MAX_TEXT_INPUT = 500  # characters in a query or a name
TOOL_TIMEOUT_SECONDS = max(1.0, min(_float("GATEWAY_TOOL_TIMEOUT_SECONDS", 15), 60))

# --- Public URLs ----------------------------------------------------------------------------
PUBLIC_URL = os.getenv("GATEWAY_PUBLIC_URL", "https://buffett-legacy-kg-gateway-production.up.railway.app").rstrip("/")
SITE_URL = os.getenv("BUFFETT_SITE_URL", "https://lightningstudios.ai/buffett-legacy").rstrip("/")
ACCESS_PAGE_URL = os.getenv("GATEWAY_ACCESS_PAGE_URL", f"mailto:{CONTACT}?subject=Buffett%20Legacy%20Open%20KG%20key")
REPO_URL = os.getenv("BUFFETT_KG_REPO_URL", "https://github.com/Lightning-Learning-Studios/buffett-legacy-kg")
DATA_LICENSE = "CC-BY-4.0"
DATA_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
ATTRIBUTION = "Buffett Legacy, Lightning Studios"
CREDIT_LINE = (
    "Data from the Buffett Legacy Open Knowledge Graph by Lightning Studios "
    f"({REPO_URL}), licensed under CC BY 4.0."
)
DISCLAIMER = (
    "Independent, not affiliated with Berkshire Hathaway or Warren Buffett's estate; not investment advice."
)

# --- Keys, rate limits and quotas -----------------------------------------------------------
REQUIRE_API_KEY = _bool("GATEWAY_REQUIRE_API_KEY", True)
API_KEYS = {key.strip() for key in os.getenv("GATEWAY_API_KEYS", "").split(",") if key.strip()}
RATE_PER_MINUTE = max(1, _int("GATEWAY_RATE_PER_MINUTE", 60))
RATE_BURST = max(1, _int("GATEWAY_RATE_BURST", 20))
DAILY_QUOTA = max(1, _int("GATEWAY_DAILY_QUOTA", 5000))
MAX_IN_FLIGHT = max(1, _int("GATEWAY_MAX_IN_FLIGHT", 4))
KEY_LIMITS = os.getenv("GATEWAY_KEY_LIMITS", "")
KEY_CACHE_SECONDS = max(0.0, _float("GATEWAY_KEY_CACHE_SECONDS", 60))
FAILED_AUTH_PER_MINUTE = max(1, _int("GATEWAY_FAILED_AUTH_PER_MINUTE", 30))
KEY_LOOKUPS_PER_SECOND = max(0.1, _float("GATEWAY_KEY_LOOKUPS_PER_SECOND", 5))
TRUSTED_PROXY_HOPS = max(0, _int("GATEWAY_TRUSTED_PROXY_HOPS", 1))
MAX_BODY_BYTES = _int("GATEWAY_MAX_BODY_BYTES", 65536)

# --- Sign-in-free mode (the plugin door), off by default --------------------------------------
# With it on, a request with no key is served under a per-address identity with these tighter
# limits. A request that sends a key is still checked, and a wrong key is still refused.
OPEN_ACCESS = _bool("GATEWAY_OPEN_ACCESS", False)
OPEN_RATE_PER_MINUTE = max(1, _int("GATEWAY_OPEN_RATE_PER_MINUTE", 20))
OPEN_RATE_BURST = max(1, _int("GATEWAY_OPEN_RATE_BURST", 10))
OPEN_DAILY_QUOTA = max(1, _int("GATEWAY_OPEN_DAILY_QUOTA", 500))
OPEN_MAX_IN_FLIGHT = max(1, _int("GATEWAY_OPEN_MAX_IN_FLIGHT", 2))
# All sign-in-free requests together, whatever address they come from.
OPEN_TOTAL_IN_FLIGHT = max(1, _int("GATEWAY_OPEN_TOTAL_IN_FLIGHT", 16))

# --- HTTP server ----------------------------------------------------------------------------
HOST = os.getenv("HOST", "0.0.0.0")
PORT = _int("PORT", 8000)
ALLOWED_HOSTS = _list("GATEWAY_ALLOWED_HOSTS", "127.0.0.1,127.0.0.1:*,localhost,localhost:*")
ALLOWED_ORIGINS = _list("GATEWAY_ALLOWED_ORIGINS", "https://lightningstudios.ai")


def clamp_limit(requested: int | None, *, maximum: int | None = None) -> int:
    """A positive result limit within the configured public bound."""
    cap = max(1, MAX_LIMIT if maximum is None else maximum)
    if requested is None or not isinstance(requested, int) or requested < 1:
        return min(DEFAULT_LIMIT, cap)
    return min(int(requested), cap)


def clean_text(value: str | None, *, field: str = "text", maximum: int = MAX_TEXT_INPUT) -> str:
    """Trim a caller's text and refuse an empty or oversized value."""
    text = (value or "").strip()
    if not text:
        raise ValueError(f"{field} cannot be empty")
    if len(text) > maximum:
        raise ValueError(f"{field} is longer than {maximum} characters")
    return text


def clean_year(value: int | None, *, field: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or not 1900 <= value <= 2100:
        raise ValueError(f"{field} must be a year such as 1987")
    return value
