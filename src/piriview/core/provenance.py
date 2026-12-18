"""Stable user identity and immutable authorship records.

Authentication owns the active session.  Domain records keep only immutable
snapshots so a later username change cannot rewrite who created prior work.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4


MAX_ID_LENGTH = 128
MAX_NAME_LENGTH = 128


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _required_text(value: str, name: str, limit: int) -> str:
    value = str(value or "").strip()
    if not value or len(value) > limit or any(character in value for character in "\r\n\t"):
        raise ValueError(f"Invalid {name}")
    return value


@dataclass(frozen=True)
class UserIdentity:
    """Stable local or account identity without credentials."""

    user_id: str
    username: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "user_id", _required_text(self.user_id, "user identity", MAX_ID_LENGTH))
        object.__setattr__(self, "username", _required_text(self.username, "username", MAX_NAME_LENGTH))


    @property
    def device_local(self):
        return self.user_id.startswith("local:device-")

    @property
    def session_label(self):
        return "Local workspace (no account)" if self.device_local else f"Signed in: {self.username}"


def account_identity(namespace, user):
    """Keep the UUID wire format. Bind accounts to their service, even on ID reuse."""
    from hashlib import sha256
    from uuid import UUID
    # Custom UUIDv8 with a 48-bit issuer tag and 74 bits of scoped account hash.
    raw = bytearray.fromhex(namespace[:12]) + bytearray(
        sha256((namespace + ":" + user.user_id).encode("ascii")).digest()[:10])
    raw[6] = 0x80 | (raw[6] & 15)
    raw[8] = 0x80 | (raw[8] & 63)
    return UserIdentity(str(UUID(bytes=bytes(raw))), user.username)


def require_same_service(user, issuer_id):
    """Email alone cannot authorize an invitation from a different service."""
    from uuid import UUID
    try:
        recipient = UUID(user.user_id)
    except ValueError:
        raise ValueError("An account is required for this invitation.") from None
    if recipient.version == 8:
        issuer = UUID(issuer_id)
        if issuer.version != 8 or issuer.bytes[:6] != recipient.bytes[:6]:
            raise ValueError("This invitation belongs to another account service.")


@dataclass(frozen=True)
class Attribution:
    """Who created a persisted record, captured at the creation time."""

    user_id: str
    username: str
    recorded_at: str
    origin: str = "local"

    def __post_init__(self) -> None:
        object.__setattr__(self, "user_id", _required_text(self.user_id, "attribution identity", MAX_ID_LENGTH))
        object.__setattr__(self, "username", _required_text(self.username, "attribution username", MAX_NAME_LENGTH))
        if self.recorded_at:
            try:
                timestamp = datetime.fromisoformat(self.recorded_at.replace("Z", "+00:00"))
            except ValueError as error:
                raise ValueError("Invalid attribution timestamp") from error
            if timestamp.tzinfo is None:
                raise ValueError("Attribution timestamp requires a timezone")
        if self.origin not in ("local", "legacy"):
            raise ValueError("Invalid attribution origin")

    @classmethod
    def capture(cls, user: UserIdentity) -> "Attribution":
        if not isinstance(user, UserIdentity):
            raise TypeError("Attribution requires an authenticated user")
        return cls(user.user_id, user.username, utc_now_iso())

    @property
    def display_name(self) -> str:
        return self.username if self.origin == "local" else "Unknown (legacy project)"


LEGACY_ATTRIBUTION = Attribution("legacy-unknown", "Unknown user", "", "legacy")


def attribution_from_dict(payload) -> Attribution:
    if not isinstance(payload, dict) or set(payload) != {"user_id", "username", "recorded_at", "origin"}:
        raise ValueError("Invalid creator attribution")
    return Attribution(**payload)


@dataclass(frozen=True)
class ProjectProvenance:
    """Stable project authorship plus the most recent saver."""

    project_id: str
    created_by: Attribution
    last_saved_by: Attribution

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_id", _required_text(self.project_id, "project identity", MAX_ID_LENGTH))
        if not isinstance(self.created_by, Attribution) or not isinstance(self.last_saved_by, Attribution):
            raise ValueError("Invalid project provenance")

    @classmethod
    def first_save(cls, user: UserIdentity) -> "ProjectProvenance":
        attribution = Attribution.capture(user)
        return cls("project:" + uuid4().hex, attribution, attribution)

    def saved_by(self, user: UserIdentity) -> "ProjectProvenance":
        return ProjectProvenance(self.project_id, self.created_by, Attribution.capture(user))


DEFAULT_PROJECT_PROVENANCE = ProjectProvenance(
    "project:unspecified", LEGACY_ATTRIBUTION, LEGACY_ATTRIBUTION,
)


def project_provenance_from_dict(payload) -> ProjectProvenance:
    if not isinstance(payload, dict) or set(payload) != {"project_id", "created_by", "last_saved_by"}:
        raise ValueError("Invalid project provenance")
    return ProjectProvenance(
        payload["project_id"], attribution_from_dict(payload["created_by"]),
        attribution_from_dict(payload["last_saved_by"]),
    )
