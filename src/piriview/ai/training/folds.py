"""Durable fold history, separate from portable experiment configuration.

Only the execution owner writes history. A per-experiment OS lock prevents a
second PiriView from recovering a live queue as interrupted or running it twice.
"""

import json
import os
import tempfile
from dataclasses import fields, replace
from datetime import UTC, datetime
from pathlib import Path

from piriview.ai.contracts.common import canonical_json, record_digest
from piriview.ai.experiments.setup import effective_plan, partition_status
from .augmentation import provenance as augmentation_provenance
from piriview.ai.training.pipeline import (
    TRAINING_STAGE_ID,
    build_single_model_pipeline,
    read_single_model_pipeline,
)

STATES = {
    "pending",
    "preparing",
    "running",
    "cancelling",
    "completed",
    "failed",
    "cancelled",
    "interrupted",
}
ACTIVE = {"preparing", "running", "cancelling"}


def now():
    return datetime.now(UTC).isoformat()


def safe_path(path):
    path = Path(path)
    if path.is_symlink() or any(p.is_symlink() for p in path.parents):
        raise ValueError("TRAIN history/output cannot use symbolic links")
    return path


def experiment_lock_path(state):
    return safe_path(
        state.work_root() / "locks" / f"training.{state.selected_experiment_id}.lock"
    )


def atomic_json(path, value):
    path = safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".fold-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(canonical_json(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def configuration_identity(entry, preprocessing_identity):
    config = entry.configuration
    saved = read_single_model_pipeline(config.pipeline)[2]
    # Preserve every pre-AUG-07 default field in the legacy digest exactly.
    settings = {
        f.name: getattr(saved, f.name)
        for f in fields(saved)
        if f.name not in {"augmentation", "representation_mode", "slice_field_ids"}
    }
    if saved.representation_mode != "whole_volume":
        settings["representation_mode"] = saved.representation_mode
        settings["slice_field_ids"] = saved.slice_field_ids
    if saved.augmentation is not None:
        settings["augmentation"] = saved.augmentation.to_dict()
    for key in (
        "output_directory",
        "preprocessing_directory",
        "preprocessing_source",
        "fold",
    ):
        settings.pop(key, None)
    stage = config.pipeline.get_stage(TRAINING_STAGE_ID)
    # The saved plan, rather than a single fold's selected cases, is authoritative.
    return record_digest(
        dict(
            experiment_id=entry.experiment_id,
            dataset=config.to_dict()["dataset"],
            task=None if config.task is None else config.task.to_dict(),
            fold_plan=effective_plan(config).identity_dict(),
            settings=settings,
            seed=config.preparation.seed,
            recipe=config.preparation.recipe.to_dict(),
            engine_id=stage.configuration.engine_id,
            backend_id=stage.configuration.backend_id,
            preprocessing=preprocessing_identity,
        )
    )


class FoldRunStore:
    def __init__(self, entry, root, preprocessing_identity):
        self.entry = entry
        self.plan = effective_plan(entry.configuration)
        if self.plan is None:
            raise ValueError("Save a fold plan before training")
        if partition_status(entry.configuration) != "Ready":
            raise ValueError(
                "Saved fold plan is invalid or violates grouping constraints"
            )
        self.identity = configuration_identity(entry, preprocessing_identity)
        self.root = safe_path(Path(root) / "training" / self.identity)
        self.path = self.root / "runs.json"
        self.records = [
            dict(
                fold=i,
                state="pending",
                identity=self.identity,
                started=None,
                ended=None,
                updated=None,
                checkpoint=None,
                resumable=False,
                epoch=None,
                log_path=None,
                artifacts=[],
                message="Not started",
                attempt=0,
            )
            for i in range(len(self.plan.folds))
        ]
        if self.path.exists():
            if safe_path(self.path).stat().st_size > 2 * 1024**2:
                raise ValueError("TRAIN history exceeds the supported size")
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if (
                value.get("schema_version") != 1
                or value.get("experiment_id") != entry.experiment_id
                or value.get("identity") != self.identity
                or not isinstance(value.get("folds"), list)
                or len(value["folds"]) != len(self.records)
            ):
                raise ValueError(
                    "TRAIN history belongs to another experiment/configuration"
                )
            for i, record in enumerate(value["folds"]):
                if (
                    set(record) != set(self.records[i])
                    or record["fold"] != i
                    or record["identity"] != self.identity
                    or record["state"] not in STATES
                    or type(record["attempt"]) is not int
                    or record["attempt"] < 0
                    or type(record["resumable"]) is not bool
                    or not isinstance(record["artifacts"], list)
                    or (
                        record["epoch"] is not None
                        and (type(record["epoch"]) is not int or record["epoch"] < 0)
                    )
                ):
                    raise ValueError("Invalid fold history")
                paths = [record["log_path"], *record["artifacts"]]
                if record["checkpoint"] is not None:
                    if (
                        not isinstance(record["checkpoint"], dict)
                        or "path" not in record["checkpoint"]
                    ):
                        raise ValueError("Invalid checkpoint evidence")
                    paths.append(record["checkpoint"]["path"])
                for path in paths:
                    if path is not None and (
                        not isinstance(path, str)
                        or not safe_path(path)
                        .resolve()
                        .is_relative_to(self.root.resolve())
                    ):
                        raise ValueError(
                            "Fold history references output outside this experiment/configuration"
                        )
                # Serialized paths are evidence only; never commands or deletion targets.
            self.records = value["folds"]

    def save(self):
        atomic_json(
            self.path,
            dict(
                schema_version=1,
                experiment_id=self.entry.experiment_id,
                identity=self.identity,
                folds=self.records,
                augmentation=augmentation_provenance(
                    read_single_model_pipeline(self.entry.configuration.pipeline)[
                        2
                    ].augmentation
                ),
            ),
        )

    def update(self, fold, **changes):
        if "state" in changes and changes["state"] not in STATES:
            raise ValueError("Invalid fold state")
        record = dict(self.records[fold], **changes, updated=now())
        self.records[fold] = record
        self.save()
        return record

    def fold_root(self, fold):
        return self.root / f"fold_{fold}" / f"attempt_{self.records[fold]['attempt']}"

    def pipeline(self, fold):
        config = self.entry.configuration
        settings = read_single_model_pipeline(config.pipeline)[2]
        # Legacy preprocessing remains at its original location, read-only to runs.
        source = settings.preprocessing_source or (
            settings.output_directory if not settings.preprocessing_directory else ""
        )
        settings = replace(
            settings,
            fold=fold,
            output_directory=str(self.fold_root(fold)),
            preprocessing_source=source,
        )
        membership = self.plan.folds[fold]
        prep = replace(
            config.preparation,
            output_directory=settings.output_directory,
            cases=tuple(
                replace(
                    c,
                    partition="validation"
                    if c.case_id in membership.validation
                    else "train",
                )
                for c in config.preparation.cases
            ),
        )
        return build_single_model_pipeline(config.dataset, prep, settings)

    def ownership(self, fold):
        return dict(
            schema_version=1,
            experiment_id=self.entry.experiment_id,
            identity=self.identity,
            fold=fold,
            attempt=self.records[fold]["attempt"],
        )

    def recover(self, engine):
        capabilities = engine.training_capabilities()
        changed = False
        for i, record in enumerate(self.records):
            info = (
                engine.inspect_training(
                    self.entry.configuration.dataset,
                    self.pipeline(i),
                    self.ownership(i),
                )
                if capabilities.get("checkpoint_discovery", False)
                else dict(checkpoint=None, epoch=record["epoch"])
            )
            if record["state"] in ACTIVE:
                record.update(
                    state="interrupted",
                    ended=now(),
                    message="Execution owner is no longer active; inspect checkpoint or restart.",
                )
                changed = True
            if record["state"] != "pending":
                new = dict(
                    checkpoint=info.get("checkpoint"),
                    resumable=bool(info.get("checkpoint"))
                    and record["state"] != "completed"
                    and capabilities.get("resume", False),
                    epoch=info.get("epoch"),
                    log_path=info.get("log_path") or record["log_path"],
                )
                if any(record[k] != v for k, v in new.items()):
                    record.update(new)
                    changed = True
        if changed:
            self.save()

    def select(self, mode, selected=(), action="continue"):
        if mode not in {"all", "pending", "selected"} or action not in {
            "continue",
            "resume",
            "restart",
        }:
            raise ValueError("Choose a fold execution mode/action")
        indices = range(len(self.records)) if mode != "selected" else tuple(selected)
        if (
            not indices
            or any(
                type(i) is not int or not 0 <= i < len(self.records) for i in indices
            )
            or len(set(indices)) != len(indices)
        ):
            raise ValueError("Select valid, unique folds")
        result = []
        for i in indices:
            record = self.records[i]
            status = record["state"]
            if action == "restart":
                result.append((i, False))
            elif action == "resume":
                if (
                    status not in {"interrupted", "failed", "cancelled"}
                    or not record["resumable"]
                ):
                    raise ValueError(
                        f"Fold {i} has no verified compatible checkpoint to resume"
                    )
                result.append((i, True))
            elif status == "pending":
                result.append((i, False))
            elif status == "interrupted" and record["resumable"] and mode != "pending":
                result.append((i, True))
            elif status in {"interrupted", "failed", "cancelled"} and mode != "pending":
                raise ValueError(
                    f"Fold {i} needs explicit Resume or Restart / retry. Choose Pending folds to run only untouched folds."
                )
            # Completed never retrains implicitly; attention folds need an explicit action.
        if not result:
            raise ValueError(
                "No eligible folds. Select an attention fold and choose Resume or Restart / retry."
            )
        return tuple(result)
