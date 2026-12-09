# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Settings for the Buffett Legacy chat service, read from the environment at call time.

Every setting is read when it is used, so a test can change one with monkeypatch and a
deploy can change one without a code change. The README lists every variable.
"""

from __future__ import annotations

import os
import re
from typing import List, Optional

# Howie's general mode answers with this model (a private Lightning folder,
# HOWIE_MODEL_DEFAULT). Spec 17.3.10: BUFFETT_MODEL overrides it.
DEFAULT_MODEL = "claude-sonnet-5-5"
THINKING_DEFAULT = "low"
_EFFORTS = ("low", "medium", "high")

DEFAULT_ORIGINS = (
    "https://lightningstudios.ai",
    "https://www.lightningstudios.ai",
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:5175",
    "http://127.0.0.1:5173",
)


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name) or default)
    except ValueError:
        return default


def model() -> str:
    return (os.getenv("BUFFETT_MODEL") or DEFAULT_MODEL).strip()


def is_claude5(name: str) -> bool:
    return bool(re.search(r"claude-(?:sonnet|opus|haiku|fable|mythos)-5", (name or "").lower()))


def sdk_thinking_options(name: Optional[str] = None) -> dict:
    """Same choice as Howie: adaptive thinking at low effort on Claude 5 models."""
    name = name or model()
    mode = (os.getenv("BUFFETT_THINKING") or THINKING_DEFAULT).strip().lower()
    if not is_claude5(name) or mode == "on":
        return {}
    if mode in _EFFORTS:
        return {"thinking": {"type": "adaptive"}, "effort": mode}
    return {"thinking": {"type": "disabled"}}


def chat_enabled() -> bool:
    return _bool("BUFFETT_CHAT_ENABLED", True)


def distilled_enabled() -> bool:
    """Spec 17.6.5: one setting switches every distilled (Partnership-era) item off."""
    return _bool("BUFFETT_DISTILLED_ENABLED", True)


def daily_turn_limit() -> int:
    return _int("BUFFETT_DAILY_TURN_LIMIT", 30)


def tool_calls_per_turn() -> int:
    return _int("BUFFETT_TOOL_CALLS_PER_TURN", 6)


def max_input_chars() -> int:
    return _int("BUFFETT_MAX_INPUT_CHARS", 2000)


def daily_spend_cap_usd() -> float:
    return _float("BUFFETT_DAILY_SPEND_CAP_USD", 20.0)


def response_timeout_s() -> float:
    return _float("BUFFETT_RESPONSE_TIMEOUT_SECONDS", 90.0)


def tool_timeout_s() -> float:
    return max(1.0, min(60.0, _float("BUFFETT_TOOL_TIMEOUT_SECONDS", 12.0)))


def graph_backend() -> str:
    """'neo4j' or 'jsonl'. Default: neo4j when NEO4J_URI is set, else jsonl."""
    explicit = (os.getenv("BUFFETT_GRAPH_BACKEND") or "").strip().lower()
    if explicit in {"neo4j", "jsonl"}:
        return explicit
    return "neo4j" if os.getenv("NEO4J_URI") else "jsonl"


def artifacts_dir() -> Optional[str]:
    return os.getenv("BUFFETT_ARTIFACTS_DIR") or None


def allowed_origins() -> List[str]:
    raw = os.getenv("BUFFETT_ALLOWED_ORIGINS") or os.getenv("CORS_ORIGINS")
    if not raw:
        return list(DEFAULT_ORIGINS)
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def local_dev() -> bool:
    """Local development switches (dev sign-in tokens). Never honoured on Railway."""
    if os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PROJECT_ID"):
        return False
    return _bool("BUFFETT_LOCAL_DEV", False)


def reader_base_path() -> str:
    return (os.getenv("BUFFETT_READER_BASE_PATH") or "/buffett-legacy").rstrip("/")


def alert_webhook_url() -> Optional[str]:
    return os.getenv("BUFFETT_ALERT_WEBHOOK_URL") or None


# The open door (buffett.open_door) ---------------------------------------------------------


def signed_in_daily_turn_limit() -> int:
    """The daily ceiling for every signed-in account, used when the database setting
    ``signed_in_daily_turns`` cannot be read. It is abuse protection, not a quota: the
    chat is free, and the app presents a hit as a pause."""
    return _int("BUFFETT_SIGNED_IN_DAILY_TURNS", 100)


def visitor_secret() -> Optional[str]:
    """Signs visitor tokens and keys the hashes in ``buffett_anon_usage``. Without it,
    visitor chat stays off. Changing it resets every visitor's count."""
    value = (os.getenv("BUFFETT_VISITOR_SECRET") or "").strip()
    return value if len(value) >= 32 else None


def anon_chat_env_switch() -> bool:
    """Railway kill switch for visitor chat. On by default: the database setting
    ``anon_chat_enabled`` decides. ``false`` turns visitor chat off whatever it says."""
    return _bool("BUFFETT_ANON_CHAT_ENABLED", True)


def settings_ttl_s() -> float:
    """How long the service keeps ``buffett_settings`` before reading it again."""
    return max(1.0, min(600.0, _float("BUFFETT_SETTINGS_TTL_SECONDS", 30.0)))


def client_ip_header() -> str:
    """The header the edge proxy sets to the visitor's address. Railway sets X-Real-IP."""
    return (os.getenv("BUFFETT_CLIENT_IP_HEADER") or "x-real-ip").strip().lower()
