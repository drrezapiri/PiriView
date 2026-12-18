"""SQLite persistence for the local AI registry."""

from __future__ import annotations

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from typing import Iterable, Iterator

from .models import (
    ArtifactInspection,
    InstallationState,
    IntegrityState,
    RegistryEntry,
    RegistryError,
    RuntimeState,
)


SCHEMA_VERSION = 1


class SQLiteRegistryStore:
    """One small, dependency-free registry index.

    Files and manifests stay on disk. SQLite stores only catalogue/lifecycle
    metadata and never contains model weights or patient arrays.
    """

    def __init__(self, database_path: Path, *, busy_timeout_ms: int = 5_000):
        self.database_path = Path(database_path)
        self.busy_timeout_ms = max(0, int(busy_timeout_ms))
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=self.busy_timeout_ms / 1_000,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA journal_mode = DELETE")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS registry_schema (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    version INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO registry_schema(singleton, version) VALUES (1, 1);

                CREATE TABLE IF NOT EXISTS installations (
                    install_id TEXT PRIMARY KEY,
                    package_id TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    package_sha256 TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    managed_relpath TEXT NOT NULL UNIQUE,
                    source_path TEXT,
                    state TEXT NOT NULL,
                    integrity TEXT NOT NULL,
                    runtime TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                    installed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    total_bytes INTEGER NOT NULL CHECK (total_bytes >= 0),
                    UNIQUE(package_id, model_version)
                );

                CREATE TABLE IF NOT EXISTS artifact_references (
                    install_id TEXT NOT NULL REFERENCES installations(install_id) ON DELETE CASCADE,
                    artifact_id TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    role TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
                    sha256 TEXT NOT NULL,
                    PRIMARY KEY (install_id, artifact_id),
                    UNIQUE (install_id, relative_path)
                );

                CREATE TABLE IF NOT EXISTS operation_journal (
                    operation_id TEXT PRIMARY KEY,
                    operation_kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    install_id TEXT,
                    package_id TEXT,
                    model_version TEXT,
                    package_sha256 TEXT,
                    stage_relpath TEXT,
                    final_relpath TEXT,
                    trash_relpath TEXT,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error_code TEXT
                );

                CREATE TABLE IF NOT EXISTS profile_defaults (
                    profile_id TEXT NOT NULL,
                    package_id TEXT NOT NULL,
                    install_id TEXT NOT NULL REFERENCES installations(install_id) ON DELETE CASCADE,
                    PRIMARY KEY (profile_id, package_id)
                );

                CREATE TABLE IF NOT EXISTS trust_decisions (
                    profile_id TEXT NOT NULL,
                    package_sha256 TEXT NOT NULL,
                    adapter_id TEXT NOT NULL,
                    runtime_fingerprint TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    PRIMARY KEY (profile_id, package_sha256, adapter_id, runtime_fingerprint)
                );
                """
            )
            version = connection.execute(
                "SELECT version FROM registry_schema WHERE singleton = 1"
            ).fetchone()[0]
            if version != SCHEMA_VERSION:
                raise RegistryError(
                    "unsupported_registry_schema",
                    f"Registry schema {version} is not supported by this PiriView build.",
                )

    def get_entry(self, install_id: str, *, root: Path) -> RegistryEntry | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM installations WHERE install_id = ?", (install_id,)
            ).fetchone()
        return None if row is None else _entry(row, root)

    def find_identity(
        self, package_id: str, model_version: str, *, root: Path
    ) -> RegistryEntry | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM installations WHERE package_id = ? AND model_version = ?",
                (package_id, model_version),
            ).fetchone()
        return None if row is None else _entry(row, root)

    def list_entries(self, *, root: Path) -> tuple[RegistryEntry, ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM installations ORDER BY display_name COLLATE NOCASE, model_version"
            ).fetchall()
        return tuple(_entry(row, root) for row in rows)

    def artifacts_for(self, install_id: str) -> tuple[ArtifactInspection, ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM artifact_references WHERE install_id = ? "
                "ORDER BY artifact_id COLLATE NOCASE",
                (install_id,),
            ).fetchall()
        return tuple(
            ArtifactInspection(
                row["artifact_id"], row["relative_path"], row["role"],
                row["size_bytes"], row["sha256"],
            )
            for row in rows
        )

    def reserve_operation(
        self,
        *,
        operation_id: str,
        operation_kind: str,
        install_id: str | None,
        package_id: str | None,
        model_version: str | None,
        package_sha256: str | None,
        stage_relpath: str | None,
        final_relpath: str | None,
        trash_relpath: str | None,
        timestamp: str,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO operation_journal(
                    operation_id, operation_kind, status, install_id, package_id,
                    model_version, package_sha256, stage_relpath, final_relpath,
                    trash_relpath, started_at, updated_at, error_code
                ) VALUES (?, ?, 'reserved', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    operation_id, operation_kind, install_id, package_id,
                    model_version, package_sha256, stage_relpath, final_relpath,
                    trash_relpath, timestamp, timestamp,
                ),
            )

    def update_operation(
        self, operation_id: str, status: str, timestamp: str, error_code: str | None = None
    ) -> None:
        with self._transaction() as connection:
            changed = connection.execute(
                "UPDATE operation_journal SET status = ?, updated_at = ?, error_code = ? "
                "WHERE operation_id = ?",
                (status, timestamp, error_code, operation_id),
            ).rowcount
            if changed != 1:
                raise RegistryError("operation_missing", "Registry operation is unavailable.")

    def incomplete_operations(self) -> tuple[dict[str, object], ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM operation_journal WHERE status NOT IN ('complete', 'aborted') "
                "ORDER BY started_at, operation_id"
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def register_installation(
        self,
        *,
        entry: RegistryEntry,
        managed_relpath: str,
        artifacts: Iterable[ArtifactInspection],
        operation_id: str,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO installations(
                    install_id, package_id, model_version, package_sha256,
                    display_name, managed_relpath, source_path, state, integrity,
                    runtime, enabled, installed_at, updated_at, total_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.install_id, entry.package_id, entry.model_version,
                    entry.package_sha256, entry.display_name, managed_relpath,
                    entry.source_path, entry.state.value, entry.integrity.value,
                    entry.runtime.value, int(entry.enabled), entry.installed_at,
                    entry.updated_at, entry.total_bytes,
                ),
            )
            connection.executemany(
                """
                INSERT INTO artifact_references(
                    install_id, artifact_id, relative_path, role, size_bytes, sha256
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    (
                        entry.install_id, artifact.artifact_id,
                        artifact.relative_path, artifact.role,
                        artifact.size_bytes, artifact.sha256,
                    )
                    for artifact in artifacts
                ),
            )
            connection.execute(
                "UPDATE operation_journal SET status = 'complete', updated_at = ?, "
                "error_code = NULL WHERE operation_id = ?",
                (entry.updated_at, operation_id),
            )

    def set_enabled(self, install_id: str, enabled: bool, timestamp: str) -> None:
        with self._transaction() as connection:
            changed = connection.execute(
                "UPDATE installations SET enabled = ?, updated_at = ? WHERE install_id = ?",
                (int(enabled), timestamp, install_id),
            ).rowcount
            if changed != 1:
                raise RegistryError("installation_missing", "Model installation was not found.")
            if not enabled:
                connection.execute(
                    "DELETE FROM profile_defaults WHERE install_id = ?", (install_id,)
                )

    def set_integrity(
        self,
        install_id: str,
        integrity: IntegrityState,
        state: InstallationState,
        timestamp: str,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                "UPDATE installations SET integrity = ?, state = ?, enabled = CASE "
                "WHEN ? = 'verified' AND ? = 'installed' THEN enabled ELSE 0 END, "
                "updated_at = ? WHERE install_id = ?",
                (integrity.value, state.value, integrity.value, state.value, timestamp, install_id),
            )
            if integrity is not IntegrityState.VERIFIED or state is not InstallationState.INSTALLED:
                connection.execute(
                    "DELETE FROM profile_defaults WHERE install_id = ?", (install_id,)
                )

    def set_default(self, profile_id: str, package_id: str, install_id: str) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO profile_defaults(profile_id, package_id, install_id)
                VALUES (?, ?, ?)
                ON CONFLICT(profile_id, package_id)
                DO UPDATE SET install_id = excluded.install_id
                """,
                (profile_id, package_id, install_id),
            )

    def default_install_id(self, profile_id: str, package_id: str) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT install_id FROM profile_defaults WHERE profile_id = ? AND package_id = ?",
                (profile_id, package_id),
            ).fetchone()
        return None if row is None else str(row[0])

    def has_default(self, install_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM profile_defaults WHERE install_id = ? LIMIT 1", (install_id,)
            ).fetchone()
        return row is not None

    def mark_removing(self, install_id: str, timestamp: str) -> None:
        with self._transaction() as connection:
            changed = connection.execute(
                "UPDATE installations SET state = 'removing', enabled = 0, updated_at = ? "
                "WHERE install_id = ?",
                (timestamp, install_id),
            ).rowcount
            if changed != 1:
                raise RegistryError("installation_missing", "Model installation was not found.")

    def finish_removal(self, install_id: str, operation_id: str, timestamp: str) -> None:
        with self._transaction() as connection:
            connection.execute("DELETE FROM installations WHERE install_id = ?", (install_id,))
            connection.execute(
                "UPDATE operation_journal SET status = 'complete', updated_at = ?, "
                "error_code = NULL WHERE operation_id = ?",
                (timestamp, operation_id),
            )

    def installation_count(self) -> int:
        with closing(self._connect()) as connection:
            return int(connection.execute("SELECT COUNT(*) FROM installations").fetchone()[0])


def _entry(row: sqlite3.Row, root: Path) -> RegistryEntry:
    return RegistryEntry(
        install_id=row["install_id"],
        package_id=row["package_id"],
        model_version=row["model_version"],
        package_sha256=row["package_sha256"],
        display_name=row["display_name"],
        managed_path=root / row["managed_relpath"],
        source_path=row["source_path"],
        state=InstallationState(row["state"]),
        integrity=IntegrityState(row["integrity"]),
        runtime=RuntimeState(row["runtime"]),
        enabled=bool(row["enabled"]),
        installed_at=row["installed_at"],
        updated_at=row["updated_at"],
        total_bytes=row["total_bytes"],
    )
