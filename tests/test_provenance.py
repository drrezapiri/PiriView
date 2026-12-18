"""Authenticated creator snapshots persist without rewriting older authorship."""
from dataclasses import replace
import json
import zipfile

import numpy as np

from piriview.core.provenance import ProjectProvenance, UserIdentity
from piriview.measurements import MeasurementPlane, MeasurementService
from piriview.measurements.models import MeasurementTarget
from piriview.project import ProjectDocument, ProjectSerializer
from piriview.segmentation.service import SegmentationService


def test_new_segments_and_measurements_capture_current_user():
    user = UserIdentity("local:author", "Dr Author")
    segments = SegmentationService(user)
    identity = segments.create_segment("dataset", (2, 3, 4), np.eye(4), "Target")
    labelmap, label = segments.label(identity)
    assert labelmap.created_by.user_id == user.user_id
    assert label.created_by.username == "Dr Author"

    plane = MeasurementPlane((0, 0, 0), (0, 1, 0), (1, 0, 0), (3, 4))
    target = MeasurementTarget(0, "dataset", plane, ())
    measurements = MeasurementService(user)
    measurements.begin(target, (0, 0, 0))
    measurements.move((2, 1, 0))
    measurements.finish()
    assert measurements.records()[0].created_by.user_id == user.user_id


def test_project_and_record_authorship_roundtrip(tmp_path):
    author = UserIdentity("local:author", "Dr Author")
    saver = UserIdentity("local:saver", "Reviewer")
    segments = SegmentationService(author)
    identity = segments.create_segment("dataset", (2, 2, 2), np.eye(4), "Target")
    provenance = ProjectProvenance.first_save(author).saved_by(saver)
    document = ProjectDocument(masks=segments.maps(), project_provenance=provenance,
                               segment_selection=identity)
    path = tmp_path / "authorship.piriview"
    ProjectSerializer.save(document, path)
    restored = ProjectSerializer.load(path)
    assert restored.project_provenance.project_id == provenance.project_id
    assert restored.project_provenance.created_by.username == "Dr Author"
    assert restored.project_provenance.last_saved_by.username == "Reviewer"
    assert restored.masks[0].created_by.username == "Dr Author"
    assert restored.masks[0].labels[0].created_by.username == "Dr Author"


def test_version_14_migration_marks_authorship_unknown(tmp_path):
    user = UserIdentity("local:author", "Dr Author")
    segments = SegmentationService(user)
    segments.create_segment("dataset", (2, 2, 2), np.eye(4), "Target")
    path = tmp_path / "legacy.piriview"
    ProjectSerializer.save(ProjectDocument(masks=segments.maps(),
                           project_provenance=ProjectProvenance.first_save(user)), path)
    with zipfile.ZipFile(path) as source:
        manifest = json.loads(source.read("manifest.json"))
        mask_bytes = source.read("masks/0.npy")
    manifest["project_format_version"] = 14
    from piriview.project.migrations import VERSION_15_SCENE_KEYS
    manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items() if k in VERSION_15_SCENE_KEYS}
    manifest.pop("project_provenance")
    for mask in manifest["masks"]:
        mask.pop("created_by")
        for label in mask["labels"]:
            label.pop("created_by")
    with zipfile.ZipFile(path, "w") as target:
        target.writestr("manifest.json", json.dumps(manifest))
        target.writestr("masks/0.npy", mask_bytes)
    restored = ProjectSerializer.load(path)
    assert restored.project_provenance.created_by.display_name == "Unknown (legacy project)"
    assert restored.masks[0].labels[0].created_by.origin == "legacy"
