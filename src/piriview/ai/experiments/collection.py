"""Dataset-associated named configurations; no jobs, logs or model state."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import tempfile

from piriview.ai.contracts.common import canonical_json, strict_json_loads, uuid_text
from piriview.core.provenance import attribution_from_dict
from .document import (
    ExperimentDocument,
    FORMAT,
    MAX_BYTES,
    companion_path,
    dataset_binding,
    record_bytes,
)


@dataclass(frozen=True)
class ExperimentEntry:
    experiment_id: str
    name: str
    configuration: object
    cloned_from: str | None = None

    def __post_init__(self):
        from .state import ExperimentConfiguration

        uuid_text(self.experiment_id, "/experiment_id")
        if self.cloned_from is not None:
            uuid_text(self.cloned_from, "/cloned_from")
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or len(self.name) > 128
        ):
            raise ValueError("Experiment name must contain 1–128 characters")
        if not isinstance(self.configuration, ExperimentConfiguration):
            raise ValueError("Invalid experiment configuration")

    @property
    def status(self):
        return (
            "Configured"
            if self.configuration.pipeline
            else "Task defined"
            if self.configuration.task
            else "New"
        )

    def to_dict(self):
        config = self.configuration.to_dict()
        config.pop("dataset")
        return dict(
            experiment_id=self.experiment_id,
            name=self.name,
            cloned_from=self.cloned_from,
            configuration=config,
        )


@dataclass(frozen=True)
class DatasetExperimentsDocument:
    path: Path
    created_by: object
    file_sha256: str | None

    @classmethod
    def load(cls, dataset):
        from .state import ExperimentConfiguration

        path = companion_path(dataset.path)
        if not path.exists() and not path.is_symlink():
            return cls(path, dataset.snapshot.created_by, None), (), None
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError("Invalid AI Experiment companion file")
        raw = path.read_bytes()
        value = strict_json_loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Invalid experiment companion")
        if value.get("schema_version") == 1:
            old, config = ExperimentDocument.load(dataset)
            # Old export-created placeholders are not actual development instances.
            entries = (
                ()
                if config.preparation is None and config.pipeline is None
                else (
                    ExperimentEntry(old.experiment_id, "Existing experiment", config),
                )
            )
            return (
                cls(path, old.created_by, old.file_sha256),
                entries,
                entries[0].experiment_id if entries else None,
            )
        if (
            set(value)
            != {
                "format",
                "schema_version",
                "dataset",
                "created_by",
                "experiments",
                "selected_experiment_id",
            }
            or value["format"] != FORMAT
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 2
            or not isinstance(value["experiments"], list)
            or len(value["experiments"]) > 100
        ):
            raise ValueError("Unsupported dataset experiments format")
        expected = dataset_binding(
            dataset.snapshot, dataset.manifest_sha256, dataset.package_schema_version
        )
        if canonical_json(value["dataset"]) != canonical_json(expected):
            raise ValueError("AI experiments belong to a different Dataset version")
        ref = ExperimentConfiguration(dataset).to_dict()["dataset"]
        entries = []
        for item in value["experiments"]:
            if set(item) != {"experiment_id", "name", "cloned_from", "configuration"}:
                raise ValueError("Unsupported experiment entry")
            config = ExperimentConfiguration.from_dict(
                dict(item["configuration"], dataset=ref), dataset=dataset
            )
            entries.append(
                ExperimentEntry(
                    item["experiment_id"], item["name"], config, item["cloned_from"]
                )
            )
        ids = {e.experiment_id for e in entries}
        if len(ids) != len(entries) or (
            value["selected_experiment_id"] is not None
            and value["selected_experiment_id"] not in ids
        ):
            raise ValueError("Invalid experiment selection/duplicate identity")
        return (
            cls(
                path,
                attribution_from_dict(value["created_by"]),
                sha256(raw).hexdigest(),
            ),
            tuple(entries),
            value["selected_experiment_id"],
        )

    def save(self, state):
        dataset = state.dataset
        if dataset is None or self.path != companion_path(dataset.path):
            raise ValueError("Import the same Dataset before saving experiments")
        if self.path.is_symlink() or any(p.is_symlink() for p in self.path.parents):
            raise ValueError("Experiment companion cannot use symbolic links")
        raw = record_bytes(
            dict(
                format=FORMAT,
                schema_version=2,
                created_by=asdict(self.created_by),
                dataset=dataset_binding(
                    dataset.snapshot,
                    dataset.manifest_sha256,
                    dataset.package_schema_version,
                ),
                experiments=[e.to_dict() for e in state.experiments],
                selected_experiment_id=state.selected_experiment_id,
            )
        )
        from piriview.ai.registry.locking import RegistryMutationLock

        lock = self.path.with_name(self.path.name + ".lock")
        if lock.is_symlink():
            raise ValueError("Invalid companion lock")
        with RegistryMutationLock(lock, timeout_seconds=0):
            if self.file_sha256 is None:
                if self.path.exists():
                    raise FileExistsError(
                        "Experiment companion appeared; reopen Dataset"
                    )
            elif (
                not self.path.is_file()
                or self.path.stat().st_size > MAX_BYTES
                or sha256(self.path.read_bytes()).hexdigest() != self.file_sha256
            ):
                raise ValueError(
                    "Experiment companion changed outside this session; reopen Dataset"
                )
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=self.path.parent, prefix=".piriexperiment-", delete=False
                ) as f:
                    temporary = Path(f.name)
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temporary, self.path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return DatasetExperimentsDocument(
            self.path, self.created_by, sha256(raw).hexdigest()
        )
