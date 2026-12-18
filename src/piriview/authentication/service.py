"""Versioned local accounts with salted password hashes and atomic storage."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
from uuid import uuid4

from piriview.core.provenance import UserIdentity, utc_now_iso


AUTH_SCHEMA_VERSION = 1
PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024


def normalize_username(username: str) -> str:
    return str(username or "").strip().casefold()


def display_username(username: str) -> str:
    value = str(username or "").strip()
    if not value or len(value) > 64 or any(character in value for character in "\r\n\t"):
        raise ValueError("Enter a username of 64 characters or fewer.")
    return value


class AccountStore:
    """Small account database scoped to the current operating-system user."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)

    @staticmethod
    def _empty() -> dict:
        return {"schema_version": AUTH_SCHEMA_VERSION, "last_username": "", "users": {}}

    def load(self) -> dict:
        if not self.path.exists():
            return self._empty()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError(f"PiriView account database could not be read: {error}") from error
        if (not isinstance(payload, dict) or set(payload) != {"schema_version", "last_username", "users"}
                or payload["schema_version"] != AUTH_SCHEMA_VERSION or not isinstance(payload["users"], dict)
                or not isinstance(payload["last_username"], str)):
            raise RuntimeError("PiriView account database is invalid or uses an unsupported version.")
        return payload

    def save(self, payload: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=self.path.stem + "-", suffix=".tmp",
            dir=self.path.parent, delete=False,
        )
        temporary = Path(handle.name)
        try:
            with handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


class AuthenticationService:
    """The single owner of accounts and the current authenticated identity."""

    def __init__(self, store: AccountStore):
        self.store = store
        self._current_user: UserIdentity | None = None

    @property
    def current_user(self) -> UserIdentity | None:
        return self._current_user

    def has_users(self) -> bool:
        return bool(self.store.load()["users"])

    def last_username(self) -> str:
        return self.store.load()["last_username"]

    def local_profiles(self) -> tuple[UserIdentity, ...]:
        """Public identity directory for local project membership; no credentials."""
        profiles = []
        for record in self.store.load()['users'].values():
            if isinstance(record, dict) and record.get('enabled', True):
                try:
                    profiles.append(UserIdentity(record['user_id'], record['username']))
                except (KeyError, ValueError):
                    raise RuntimeError('Invalid local profile identity') from None
        if len({p.user_id for p in profiles}) != len(profiles):
            raise RuntimeError('Duplicate local profile identity')
        return tuple(sorted(profiles, key=lambda p: p.username.casefold()))

    @staticmethod
    def _derive(password: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)

    @staticmethod
    def _validate_password(password: str) -> str:
        password = str(password)
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            raise ValueError(f"Password must contain at least {MIN_PASSWORD_LENGTH} characters.")
        return password

    def create_user(self, username: str, password: str) -> UserIdentity:
        username = display_username(username)
        password = self._validate_password(password)
        normalized = normalize_username(username)
        payload = self.store.load()
        if normalized in payload["users"]:
            raise ValueError("That username already exists.")
        salt = secrets.token_bytes(SALT_BYTES)
        identity = UserIdentity("local:" + uuid4().hex, username)
        payload["users"][normalized] = {
            "user_id": identity.user_id,
            "username": identity.username,
            "password_scheme": "pbkdf2_hmac_sha256",
            "iterations": PBKDF2_ITERATIONS,
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "hash_b64": base64.b64encode(self._derive(password, salt)).decode("ascii"),
            "created_at": utc_now_iso(),
            "last_login_at": utc_now_iso(),
            "enabled": True,
        }
        payload["last_username"] = identity.username
        self.store.save(payload)
        self._current_user = identity
        return identity

    def authenticate(self, username: str, password: str) -> UserIdentity | None:
        normalized = normalize_username(username)
        if not normalized:
            return None
        payload = self.store.load()
        record = payload["users"].get(normalized)
        if not isinstance(record, dict) or not bool(record.get("enabled", True)):
            return None
        try:
            if record.get("password_scheme") != "pbkdf2_hmac_sha256":
                return None
            iterations = int(record["iterations"])
            salt = base64.b64decode(record["salt_b64"], validate=True)
            expected = base64.b64decode(record["hash_b64"], validate=True)
            if iterations != PBKDF2_ITERATIONS or len(salt) != SALT_BYTES or len(expected) != 32:
                return None
            candidate = self._derive(str(password), salt, iterations)
            identity = UserIdentity(record["user_id"], record["username"])
        except (KeyError, TypeError, ValueError):
            return None
        if not hmac.compare_digest(candidate, expected):
            return None
        record["last_login_at"] = utc_now_iso()
        payload["last_username"] = identity.username
        self.store.save(payload)
        self._current_user = identity
        return identity

    def verify_legacy_id(self, user_id: str, password: str) -> UserIdentity | None:
        """Prove one exact legacy ID without signing in or altering the account file."""
        if not isinstance(user_id, str) or not user_id.startswith('local:'):
            return None
        matches = [record for record in self.store.load()['users'].values()
                   if isinstance(record, dict) and record.get('user_id') == user_id]
        if len(matches) != 1 or not matches[0].get('enabled', True):
            return None
        record = matches[0]
        try:
            if record['password_scheme'] != 'pbkdf2_hmac_sha256':
                return None
            iterations = int(record['iterations'])
            salt = base64.b64decode(record['salt_b64'], validate=True)
            expected = base64.b64decode(record['hash_b64'], validate=True)
            if iterations != PBKDF2_ITERATIONS or len(salt) != SALT_BYTES or len(expected) != 32:
                return None
            candidate = self._derive(str(password), salt, iterations)
            identity = UserIdentity(record['user_id'], record['username'])
        except (KeyError, TypeError, ValueError):
            return None
        return identity if hmac.compare_digest(candidate, expected) else None

    def logout(self) -> None:
        self._current_user = None
