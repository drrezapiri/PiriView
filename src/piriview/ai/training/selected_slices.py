"""Explicit selected-slice preparation; ordinary Text fields are never parsed here.

The source is a complete case-level portable Dataset. Each requested sample retains
its source case and field, so folds are assigned before the slice is extracted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256

import numpy as np

from piriview.ai.execution.geometry import geometry_digest, validated_affine
from piriview.app.slice_metadata import SCHEMA

AXES = {"axial": 0, "coronal": 1, "sagittal": 2}
VERSION = "selected_slices.v1"


@dataclass(frozen=True)
class SelectedSlice:
    case_id: str
    field_id: str
    image_id: str
    axis: str
    index: int
    source_sha256: str
    geometry_sha256: str
    source_text: str

    @property
    def sample_id(self):
        return "pv_slice_" + sha256(
            json.dumps([self.case_id, self.field_id, self.axis, self.index],
                       separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:24]


def parse_slice(text, *, case_id, field_id, image_id, source_sha256,
                shape, affine):
    """Validate one TRAIN-06 interchange record against the actual source grid."""
    if not isinstance(text, str) or not text or len(text) > 262144:
        raise ValueError("Selected slice metadata must be a nonempty Text value")
    try:
        value = json.loads(text)
    except (ValueError, TypeError) as error:
        raise ValueError("Selected slice metadata is not valid JSON") from error
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise ValueError(f"Selected slice metadata requires {SCHEMA}")
    source, selection = value.get("source"), value.get("slice")
    if not isinstance(source, dict) or not isinstance(selection, dict):
        raise ValueError("Selected slice metadata needs source and slice objects")
    if source.get("case_id") != case_id:
        raise ValueError("Selected slice belongs to a different source case")
    if source.get("image_id") != image_id or source.get("content_sha256") != source_sha256:
        raise ValueError("Selected slice belongs to a different source image")
    shape = tuple(shape)
    if len(shape) != 3 or any(type(n) is not int or n < 1 for n in shape):
        raise ValueError("Selected slice requires a regular 3D source image")
    affine = validated_affine(affine)
    actual_geometry = geometry_digest(shape, affine)
    if source.get("geometry_sha256") != actual_geometry:
        raise ValueError("Selected slice source geometry has changed")
    axis, index = selection.get("axis"), selection.get("index")
    if axis not in AXES:
        raise ValueError("Unsupported selected slice axis")
    count = shape[AXES[axis]]
    if selection.get("index_base") != 0 or type(selection.get("index_base")) is not int:
        raise ValueError("Selected slice index must be zero based")
    if type(index) is not int or not 0 <= index < count or type(selection.get("count")) is not int or selection["count"] != count:
        raise ValueError("Selected slice index/count does not match the source volume")
    normalized = 0.0 if count == 1 else index / (count - 1)
    stored = selection.get("normalized_position")
    if type(stored) not in (int, float) or not np.isfinite(stored) or not np.isclose(stored, normalized, atol=1e-10, rtol=0):
        raise ValueError("Selected slice normalized position is inconsistent")
    coordinates = np.asarray([(n - 1) / 2 for n in shape], dtype=float)
    coordinates[AXES[axis]] = index
    world = affine[:3, :3] @ coordinates[::-1] + affine[:3, 3]
    try:
        stated = np.asarray(selection.get("world_center_lps_mm"), dtype=float)
    except (TypeError, ValueError) as error:
        raise ValueError("Selected slice physical position is invalid") from error
    if stated.shape != (3,) or not np.isfinite(stated).all() or not np.allclose(stated, world, atol=1e-5, rtol=0):
        raise ValueError("Selected slice physical position is inconsistent with source geometry")
    return SelectedSlice(case_id, field_id, image_id, axis, index,
                         source_sha256, actual_geometry, text)


def extract_slice(volume, selection, *, affine, segmentation=None, target_affine=None):
    """Return a plane and optional exact aligned label plane, without resampling."""
    volume = np.asarray(volume)
    if volume.ndim != 3 or selection.axis not in AXES or selection.index >= volume.shape[AXES[selection.axis]]:
        raise ValueError("Selected slice is outside the source image")
    if geometry_digest(volume.shape, affine) != selection.geometry_sha256:
        raise ValueError("Selected slice source geometry has changed")
    plane = np.take(volume, selection.index, axis=AXES[selection.axis])
    if segmentation is None:
        return plane, None
    segmentation = np.asarray(segmentation)
    if segmentation.shape != volume.shape or target_affine is None or not np.allclose(
        validated_affine(target_affine), validated_affine(affine), rtol=0, atol=1e-5
    ):
        raise ValueError("Selected slice target is not aligned with its source image")
    if segmentation.dtype.kind not in "iu":
        raise ValueError("Selected slice labels must be integer values")
    return plane, np.take(segmentation, selection.index, axis=AXES[selection.axis])


def selected_samples(snapshot, fields, image_id, geometries):
    """Resolve selected Text values once; never split or shuffle derived samples."""
    if not fields or len(set(fields)) != len(fields):
        raise ValueError("Select one or more distinct Text case fields")
    result, axes = [], set()
    for case, detail in zip(snapshot.cases, snapshot.metadata["cases"]):
        channel = next((v for v in detail["inputs"] if v["channel_id"] == image_id), None)
        if channel is None:
            raise ValueError(f"{detail['case_name']}: missing selected image channel")
        shape, affine = geometries[case.case_id]
        count = 0
        for field_id in fields:
            field = next((v for v in detail.get("case_fields", ()) if v["field_id"] == field_id), None)
            if field is None or field.get("kind") != "text":
                raise ValueError(f"{detail['case_name']}: selected field {field_id} is not Text")
            value = field.get("value")
            if value is None or value == "":
                continue
            try:
                sample = parse_slice(value, case_id=detail["batch_case_id"], field_id=field_id,
                                     image_id=image_id, source_sha256=channel["content_sha256"],
                                     shape=shape, affine=affine)
            except ValueError as error:
                raise ValueError(f"{detail['case_name']} / {field['name']}: {error}") from error
            result.append(sample)
            axes.add(sample.axis)
            count += 1
        if count == 0:
            raise ValueError(f"{detail['case_name']}: no selected slices in the configured Text fields")
    if len(axes) != 1:
        raise ValueError("Selected slice fields contain mixed axes")
    if len({s.sample_id for s in result}) != len(result):
        raise ValueError("Selected slice sample identities are duplicated")
    return tuple(result)


def representation_fingerprint(dataset_identity, fields, samples):
    payload = [VERSION, dataset_identity, list(fields),
               [[s.case_id, s.field_id, s.axis, s.index, s.source_sha256,
                 s.geometry_sha256, s.source_text] for s in samples]]
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()
