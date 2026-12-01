"""Generated secrets persisted under data/secrets (mode 0600), created on first use."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from sentinelml.errors import ConfigurationError

SESSION_KEY = "session_key"
SANDBOX_TOKEN = "sandbox_token"


def read_or_create_secret(secrets_dir: Path, name: str) -> str:
    secret_path = secrets_dir / name
    try:
        if secret_path.exists():
            value = secret_path.read_text(encoding="utf-8").strip()
            if value:
                return value
        secrets_dir.mkdir(parents=True, exist_ok=True)
        value = secrets.token_urlsafe(48)
        staging_path = secret_path.with_name(secret_path.name + ".tmp")
        descriptor = os.open(staging_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as secret_file:
            secret_file.write(value)
        try:
            # Another process may have created it at the same time; keep whichever landed first.
            os.link(staging_path, secret_path)
        except FileExistsError:
            value = secret_path.read_text(encoding="utf-8").strip()
        finally:
            staging_path.unlink(missing_ok=True)
        return value
    except OSError as error:
        raise ConfigurationError([f"Cannot read or create secret file {secret_path}: {error}"]) from error
