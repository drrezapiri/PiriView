"""Explicit, read-only per-fold validation comparison on native saved masks.

No framework loading, retraining, ensemble reinterpretation or aggregate-score
adjustment. Only the existing TRAIN Dice/IoU metrics and aggregation are used.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import math
import stat
import statistics

from .postprocessing import IMPLEMENTATION, SPECIAL_LABEL_NAMES, apply_array, operation_definition, spatial_spacing


@dataclass(frozen=True)
class ValidationPair:
    fold: int
    case_id: str
    prediction: Path
    reference: Path


def file_evidence(path, *, hash_content=False):
    from piriview.ai.training.folds import safe_path
    path = safe_path(Path(path))
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 512 * 1024**2:
        raise ValueError("Validation mask is unsafe or exceeds the file size limit")
    evidence = dict(path=str(path), size=info.st_size, mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)
    if hash_content:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while block := stream.read(1024**2):
                digest.update(block)
        evidence["sha256"] = digest.hexdigest()
    return evidence


def current(evaluation, recipe, identity, pairs, *, verify_hash=False):
    if (not evaluation or evaluation.get("schema_version") != 1 or evaluation.get("recipe_sha256") != recipe.fingerprint
            or evaluation.get("configuration_identity") != identity
            or evaluation.get("implementation") != IMPLEMENTATION):
        return False
    expected = [(p.fold, p.case_id, str(p.prediction), str(p.reference)) for p in pairs]
    if evaluation.get("bindings") != [list(p) for p in expected]:
        return False
    try:
        from piriview.ai.experiments.results import aggregate
        expected_folds = {p.fold for p in pairs}
        records = evaluation["folds"]
        if len(records) != len(expected_folds) or {f["fold"] for f in records} != expected_folds:
            return False
        for side, aggregate_key in (("raw_metrics", "raw_aggregate"), ("postprocessed_metrics", "postprocessed_aggregate")):
            for fold in records:
                if (not isinstance(fold[side], dict) or set(fold[side]) - {"Dice", "IoU"}
                        or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in fold[side].values())):
                    return False
            actual_aggregate = aggregate([dict(fold=f["fold"], state="completed", metrics=f[side]) for f in records])
            if actual_aggregate != evaluation[aggregate_key]:
                return False
        if [s["path"] for s in evaluation["sources"]] != [str(path) for p in pairs for path in (p.prediction, p.reference)]:
            return False
        for saved in evaluation["sources"]:
            actual = file_evidence(saved["path"], hash_content=verify_hash)
            if any(actual[k] != saved[k] for k in actual):
                return False
        return bool(pairs) and len(evaluation["sources"]) == 2 * len(pairs)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _read_mask(path, allowed):
    import nibabel as nib
    import numpy as np
    from piriview.ai.execution.geometry import validated_affine
    image = nib.load(str(path))
    shape = image.shape
    if (len(shape) != 3 or any(n < 1 for n in shape) or math.prod(shape) > 128 * 1024**2
            or image.get_data_dtype().kind not in "iu" or image.header.get_xyzt_units()[0] != "mm"
            or not np.isfinite(image.affine).all()):
        raise ValueError("Validation requires bounded native 3D integer masks with millimetre geometry")
    validated_affine(np.diag([-1., -1., 1., 1.]) @ image.affine)
    values = np.asanyarray(image.dataobj)
    if not set(np.unique(values)) <= set(allowed):
        raise ValueError("Validation mask contains undeclared labels")
    # PiriView's processing kernel and prediction transport use z/y/x array order.
    # This also makes equal-size raster ties identical at evaluation and inference.
    return values.transpose(2, 1, 0), image.affine


def _metrics(prediction, reference, labels, ignore):
    import numpy as np
    valid = ~np.isin(reference, tuple(ignore))
    rows = {}
    for value in labels:
        target, predicted = (reference == value) & valid, (prediction == value) & valid
        tp = int(np.count_nonzero(target & predicted))
        fp = int(np.count_nonzero(~target & predicted))
        fn = int(np.count_nonzero(target & ~predicted))
        rows[str(value)] = dict(Dice=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
                                IoU=tp / (tp + fp + fn) if tp + fp + fn else None,
                                TP=tp, FP=fp, FN=fn)
    return rows


def _fold_metrics(cases, side, labels):
    per_class = {}
    for value in labels:
        metrics = {}
        for metric in ("Dice", "IoU"):
            values = [c[side][str(value)][metric] for c in cases if c[side][str(value)][metric] is not None]
            metrics[metric] = statistics.mean(values) if values else None
        per_class[str(value)] = metrics
    foreground = {}
    for metric in ("Dice", "IoU"):
        values = [m[metric] for m in per_class.values() if m[metric] is not None]
        if values:
            foreground[metric] = statistics.mean(values)
    return foreground, per_class


def evaluate(recipe, outputs, pairs, identity, reported, cancel=None):
    import numpy as np
    from threading import Event
    from piriview.segmentation.effects import check_cancel
    from piriview.ai.experiments.results import aggregate
    from piriview.ai.training.folds import now
    event = cancel if cancel is not None else Event()
    recipe.validate_outputs(outputs)
    if not recipe.active or not pairs:
        raise ValueError("Save an active recipe and complete a fold before evaluation")
    if len(outputs) != 1 or outputs[0].kind.value != "labelmap" or outputs[0].spatial_dimensions not in (2, 3):
        raise ValueError("This engine has no reliable validation transport for these outputs")
    output = outputs[0]
    ignore = {v.value for v in output.labels if v.name.strip().casefold() in SPECIAL_LABEL_NAMES and v.value != 0}
    # nnU-Net's selected-slice dataset may append its training-only ignore ID.
    # It is valid in the reference and never a predicted model output.
    if output.spatial_dimensions == 2 and output.coverage == "single_slice":
        ignore.add(max(v.value for v in output.labels) + 1)
    labels = [v.value for v in output.labels if v.value and v.value not in ignore]
    allowed = [v.value for v in output.labels] + list(ignore)
    sources, cases = [], {}
    for pair in pairs:
        check_cancel(event)
        try:
            before = [file_evidence(path, hash_content=True) for path in (pair.prediction, pair.reference)]
        except FileNotFoundError as error:
            raise ValueError("Raw validation predictions/references are unavailable. Evaluation requires the exact saved native masks; no metrics were inferred or overwritten.") from error
        raw, affine = _read_mask(pair.prediction, allowed)
        reference, reference_affine = _read_mask(pair.reference, allowed)
        if raw.shape != reference.shape or not np.allclose(affine, reference_affine, atol=1e-5, rtol=0):
            raise ValueError("Raw validation prediction and reference geometry differ; no resampling is inferred")
        if output.spatial_dimensions == 2:
            if raw.shape[0] != 1:
                raise ValueError("Selected-slice validation requires one source plane per sample")
            raw, reference = raw[0], reference[0]
        needs_spacing = any(o.enabled and operation_definition(o.operation_id, o.version).requires_spacing for o in recipe.operations)
        # NIfTI affine is x/y/z RAS; physical lengths are unchanged by RAS->LPS.
        spacing = spatial_spacing(np.diag([-1., -1., 1., 1.]) @ affine) if needs_spacing else None
        if spacing is not None and output.spatial_dimensions == 2:
            spacing = spacing[1:]
        processed = apply_array(raw, recipe, output.name, event, spacing=spacing)
        case = dict(case_id=pair.case_id, raw=_metrics(raw, reference, labels, ignore),
                    postprocessed=_metrics(processed, reference, labels, ignore))
        cases.setdefault(pair.fold, []).append(case)
        after = [file_evidence(path, hash_content=True) for path in (pair.prediction, pair.reference)]
        if before != after:
            raise ValueError("Validation masks changed during evaluation; retry")
        sources.extend(before)
    folds = []
    for fold, entries in sorted(cases.items()):
        raw, raw_class = _fold_metrics(entries, "raw", labels)
        processed, processed_class = _fold_metrics(entries, "postprocessed", labels)
        folds.append(dict(fold=fold, raw_metrics=raw, postprocessed_metrics=processed,
                          raw_per_class=raw_class, postprocessed_per_class=processed_class,
                          raw_reported_metrics=reported.get(fold, {}), cases=entries))
    def aggregated(side):
        return aggregate([dict(fold=f["fold"], state="completed", metrics=f[side]) for f in folds])
    result = dict(schema_version=1, implementation=IMPLEMENTATION, recipe_sha256=recipe.fingerprint,
                  configuration_identity=identity, evaluated_at=now(),
                  scope=("selected_2d_samples_not_whole_volume" if output.spatial_dimensions == 2
                         else "individual_fold_validation_not_deployment_ensemble"), folds=folds,
                  raw_aggregate=aggregated("raw_metrics"), postprocessed_aggregate=aggregated("postprocessed_metrics"),
                  weighting="equal_fold", sd_ddof=0, empty_label_policy="undefined_excluded",
                  sources=sources, bindings=[[p.fold, p.case_id, str(p.prediction), str(p.reference)] for p in pairs])
    check_cancel(event)
    if not current(result, recipe, identity, pairs, verify_hash=True):
        raise ValueError("Validation inputs changed before evaluation publication")
    return result
