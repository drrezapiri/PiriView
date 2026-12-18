"""AI-owned immutable input over the existing workspace-independent package reader.

Paths locate verified portable bytes, never an originating Batch catalogue. Import
does not copy a Dataset or create a second version store. Reverify before later use;
the package must remain available. A version-index selection pins the resolved
published version, rather than following that index's future latest version.
"""
from dataclasses import dataclass
from pathlib import Path

from piriview.ai.contracts import DatasetSnapshot


@dataclass(frozen=True)
class ExperimentDataset:
    path: Path
    snapshot: DatasetSnapshot
    # Checkpoint + portable source overrides in snapshot case order. No live owners.
    locations: tuple[tuple[Path, tuple[tuple[str, Path], ...]], ...]
    retention: str
    package_schema_version: int | None = None
    manifest_sha256: str | None = None


def import_portable_dataset(path, cancel=None):
    """Verify a published portable input without opening/creating Batch Workspace.

    The reader currently lives in batch.package for historical reasons. Its read
    operation reconstructs isolated project content through common readers, not a
    BatchStore/controller. All task/readiness restrictions belong downstream.
    """
    from piriview.batch.package import open_dataset_package
    from piriview.batch.storage import check_cancel

    package = open_dataset_package(path, cancel)
    # Honour cancellation during the final decode before handing input to its owner.
    check_cancel(cancel)
    return ExperimentDataset(
        package.root, package.snapshot,
        tuple((case.checkpoint_path, case.source_paths) for case in package.cases),
        'copied_originals', package.schema_version, package.manifest_sha256)


def verify_portable_dataset(dataset, cancel=None):
    """Reverify the same pinned package; never retarget an existing input."""
    if (not isinstance(dataset, ExperimentDataset)
            or dataset.package_schema_version is None or dataset.manifest_sha256 is None):
        raise ValueError('Choose an imported portable AI Experiment dataset')
    checked = import_portable_dataset(dataset.path, cancel)
    if checked != dataset:
        raise ValueError('Imported Dataset identity or manifest changed; import explicitly again')
    return checked
