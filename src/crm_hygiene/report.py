"""Turn findings into human-readable text."""

from __future__ import annotations


def mask_email(email: str | None) -> str:
    """Hide the local part of an address: 'anna@x.com' -> 'a***@x.com'."""
    if not email or not email.strip():
        return "—"
    local, sep, domain = email.strip().partition("@")
    if not sep:
        return local[:1] + "***"
    return f"{local[:1]}***@{domain}"
