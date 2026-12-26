"""Removes secrets from text before it leaves the cluster.

A safety net, not a guarantee: it knows common secret formats. The first
defence is that the agent's tools don't return environment variables.
"""

import re

MASK = "[REDACTED]"

PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), MASK),
    # user:password@host in a URL: keep everything except the password
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@]*:)[^\s@/]+(?=@)", re.I), rf"\1{MASK}"),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"), MASK),
    (re.compile(r"\b(?:gh[oprsu]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[a-z]-[A-Za-z0-9-]{10,}|AKIA[A-Z0-9]{16})"), MASK),
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"), MASK),  # Telegram bot token
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"), MASK),  # JWT
    (re.compile(r"(\bBearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.I), rf"\1{MASK}"),
    # password=..., "api_key": "...", also inside escaped JSON
    (
        re.compile(r"((?:password|passwd|secret|token|api[_-]?key)\\?[\"']?\s*[:=]\s*\\?[\"']?)(?!\[REDACTED)[^\s\"'\\,;}]{6,}", re.I),
        rf"\1{MASK}",
    ),
    # long random hex, like the passwords from infra/create-secrets.ps1,
    # but not image digests
    (re.compile(r"(?<!sha256:)\b[0-9a-f]{40,}\b", re.I), MASK),
]


def redact(text: str) -> str:
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_messages(value, key: str = ""):
    """Clean every text the model will read, and leave ids and roles alone."""
    if isinstance(value, dict):
        return {k: redact_messages(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_messages(v, key) for v in value]
    if isinstance(value, str) and key in ("content", "text", "arguments"):
        return redact(value)
    return value
