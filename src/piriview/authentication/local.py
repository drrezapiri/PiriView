"""Installation-local provenance. No credentials, account lookup or implicit migration."""
from hashlib import sha256
import os
from pathlib import Path
import secrets

from piriview.core.provenance import UserIdentity


def local_identity(root: Path) -> UserIdentity:
    """Derive a stable ID from a private seed, never from project data or a name."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    seed = root / "identity.seed"
    if seed.is_symlink():
        raise ValueError("Invalid local identity file.")
    try:
        fd = os.open(seed, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as stream:
            stream.write(secrets.token_bytes(32))
    with seed.open("rb") as stream:
        secret = stream.read(33)
    if len(secret) != 32:
        raise ValueError("Local identity is damaged. Restore your profile backup.")
    return UserIdentity("local:device-" + sha256(secret).hexdigest(), "Local workspace")
