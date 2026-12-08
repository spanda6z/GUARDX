import hashlib


def action_key(telegram_user_id: int, action: str, request_id: str) -> str:
    """Stable key to persist with a uniqueness constraint before money movement."""
    raw = f"{telegram_user_id}:{action}:{request_id}".encode()
    return hashlib.sha256(raw).hexdigest()