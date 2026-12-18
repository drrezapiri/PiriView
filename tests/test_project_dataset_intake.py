"""Unified manifest discovery and direct project selection through existing guards."""
import json

import pytest
from PySide6.QtWidgets import QDialog

from piriview.batch.package import discover_paired_imports
from piriview.segmentation.training_export import TrainingPair, export_training_pair
from piriview.ui.batch_items import BatchItemsDialog
from test_batch_experiment import dataset
from test_project_case_export import capture_case
from test_import_ui import app, viewer


def paired(tmp_path):
    c, _, _, _ = dataset(tmp_path, count=1)
    capture = capture_case(c, c.batch.store.catalogue.cases[0])
    mask = capture.masks[0]
    image = next(d for d in capture.imaging.datasets if d.dataset_id == mask.target_dataset_id)
    return c, export_training_pair(TrainingPair(image.volume, mask.affine, mask), tmp_path, 'paired', include_label_names=True)


def test_folder_discovery_claims_pair_files_once_and_revalidates_bytes(tmp_path):
    c, folder = paired(tmp_path)
    manifest = folder / 'paired_manifest.json'
    pairs, ordinary = discover_paired_imports((folder, manifest))
    assert len(pairs) == 1 and ordinary == ()
    imported = c.batch.import_training_pair(pairs[0].manifest_path, name='Reimported pair', patient_id='Reviewed group')
    document, _ = c.batch.store.read_case(imported.case_id)
    assert document.masks[0].labels[0].name == 'Lesion'
    (folder / 'paired_seg.nii.gz').write_bytes(b'changed')
    with pytest.raises(ValueError, match='missing or changed'):
        discover_paired_imports((folder,))


def test_dataset_misrouting_gets_actionable_error(tmp_path):
    folder = tmp_path / 'portable'; folder.mkdir()
    (folder / 'dataset.piridataset.json').write_text('{}')
    with pytest.raises(ValueError, match='AI experiment'):
        discover_paired_imports((folder,))
    path = tmp_path / 'snapshot.json'; path.write_text(json.dumps({'format': 'dataset'}))
    with pytest.raises(ValueError, match='open datasets'):
        discover_paired_imports((path,))




def test_add_files_routes_manifest_and_ordinary_files_through_existing_review(viewer, tmp_path, monkeypatch):
    c, folder = paired(tmp_path)
    viewer.controller.batch.attach(c.batch.store)
    viewer.batch_actions.show()
    workspace = viewer.batch_actions.dialog
    routed = []
    monkeypatch.setattr(workspace, 'import_pair', lambda path=None: routed.append(path))
    workspace.add_paths((folder,))
    assert routed == [str(folder / 'paired_manifest.json')]
    seen = []
    def reject_review(dialog):
        seen.extend(candidate.name for candidate in dialog.session.imports.scan.candidates)
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(BatchItemsDialog, 'exec', reject_review)
    workspace.add_paths((tmp_path / 'image0.nii', tmp_path / 'mask0.nii'))
    assert set(seen) == {'image0.nii', 'mask0.nii'}
    assert not hasattr(workspace, 'pair_button')
