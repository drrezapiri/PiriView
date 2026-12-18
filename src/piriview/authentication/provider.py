"""Explicit opt-in to a separately operated Supabase project."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re


@dataclass(frozen=True)
class AccountProvider:
    project: str
    publishable_key: str = field(repr=False)

    def __post_init__(self):
        if not isinstance(self.project, str) or not re.fullmatch("[a-z0-9]{20}", self.project):
            raise ValueError("Supply the project reference of your independent account service.")
        if self.namespace == "f02942c595bc5e560ad551ecd93b99aeddab8a0731e7e5683cb40ec3065d2e79":
            raise ValueError("This service is unavailable for this edition.")
        if not isinstance(self.publishable_key, str) or not re.fullmatch(
                r"sb_publishable_[a-zA-Z0-9_-]{20,128}", self.publishable_key):
            raise ValueError("Only a publishable client key is accepted.")

    @property
    def namespace(self):
        return sha256(self.project.encode("ascii")).hexdigest()

    @classmethod
    def read(cls, path: Path):
        if path.is_symlink() or path.stat().st_size > 4096:
            raise ValueError("Invalid account configuration.")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or set(data) != {"project", "publishable_key"}:
            raise ValueError("Check the fields in account.json.")
        return cls(**data)

    def client(self):
        import httpx
        from supabase import ClientOptions, create_client
        return create_client(f"https://{self.project}.supabase.co", self.publishable_key,
            options=ClientOptions(persist_session=False, auto_refresh_token=False,
                                  function_client_timeout=10,
                                  httpx_client=httpx.Client(timeout=10, follow_redirects=False)))
