"""Reference-aware cleanup of PiriView-owned experiment artifacts only."""

import shutil
from pathlib import Path

from piriview.ai.training.folds import safe_path
from piriview.ai.training.pipeline import read_single_model_pipeline


def cleanup_experiment(state, deleted):
    root = safe_path(state.experiment_output(deleted.experiment_id))
    references = []
    for entry in state.experiments:
        try:
            settings = read_single_model_pipeline(entry.configuration.pipeline)[2]
        except ValueError:
            continue
        references.extend(
            Path(p).resolve()
            for p in (
                settings.preprocessing_source,
                settings.preprocessing_directory,
                settings.output_directory,
            )
            if p
        )
    if not root.exists():
        return
    # A legacy clone may still read the original's preprocessing. Preserve that
    # source, deleting only unreferenced owned children; never cascade to clones.
    targets = [root]
    if any(
        p == root.resolve()
        or p.is_relative_to(root.resolve())
        or root.resolve().is_relative_to(p)
        for p in references
    ):
        targets = [root / "training"]
    for target in targets:
        if any(
            p == target.resolve() or p.is_relative_to(target.resolve())
            for p in references
        ):
            continue
        if target.exists():
            for child in target.rglob("*"):
                safe_path(child)
            shutil.rmtree(safe_path(target))
