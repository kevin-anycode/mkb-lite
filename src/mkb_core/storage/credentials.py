"""Secret storage for user-supplied API keys.

Secrets live in the Windows Credential Manager, never in the database or the
repository. The cloud-model panel stores one API key per provider preset under
this service name.
"""

from __future__ import annotations

from typing import Protocol

_SERVICE_PREFIX = "MKB"


class CredentialVault(Protocol):
    """Minimal keyring facade; ``account_id`` identifies one stored secret."""

    def store(self, account_id: str, secret: str) -> None: ...

    def load(self, account_id: str) -> str | None: ...

    def delete(self, account_id: str) -> None: ...


class MemoryCredentialVault:
    """Test double; production credentials must never use in-process storage."""

    def __init__(self) -> None:
        self._secrets: dict[str, str] = {}

    def store(self, account_id: str, secret: str) -> None:
        self._secrets[account_id] = secret

    def load(self, account_id: str) -> str | None:
        return self._secrets.get(account_id)

    def delete(self, account_id: str) -> None:
        self._secrets.pop(account_id, None)


class WindowsCredentialVault:
    """Thin wrapper over ``keyring``; refuses to run when keyring is unavailable."""

    def __init__(self, service_prefix: str = _SERVICE_PREFIX) -> None:
        import keyring

        self._keyring = keyring
        self._service_prefix = service_prefix

    def _service(self) -> str:
        return self._service_prefix

    def store(self, account_id: str, secret: str) -> None:
        self._keyring.set_password(self._service(), account_id, secret)

    def load(self, account_id: str) -> str | None:
        try:
            secret: str | None = self._keyring.get_password(self._service(), account_id)
        except Exception:
            return None
        return secret

    def delete(self, account_id: str) -> None:
        try:
            self._keyring.delete_password(self._service(), account_id)
        except Exception:
            return None
