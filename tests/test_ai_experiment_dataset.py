"""TRAIN-00B: portable input ownership without live Batch or Qt dependencies."""
from dataclasses import FrozenInstanceError
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.ai.experiments import import_portable_dataset, verify_portable_dataset
from piriview.batch.dataset import DatasetCaseSelection
from piriview.batch.package import export_dataset_package
from piriview.batch.storage import BatchStore
from piriview.project.serializer import ProjectSerializer
from test_batch import setup_batch, register
from test_batch_e_fields import setup_fields
from test_batch_experiment import dataset
from test_batch_f_integration import _case
from test_batch_g_dataset import create, selection
from test_fusion import fusion_pair  # noqa: F401 -- pytest fixture


def inventory(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('kind', ('image', 'image_masks', 'fusion', 'fusion_masks', 'masks'))
def test_independent_portable_content_without_originals(kind, tmp_path, fusion_pair, monkeypatch):  # noqa: F811
    c, case = _case(kind, tmp_path, fusion_pair)
    case = c.batch.store.update_case(case.case_id, name=case.name, patient_id='')
    completeness = TargetCompleteness.COMPLETE_POSITIVE if kind == 'masks' else (
        TargetCompleteness.COMPLETE_NEGATIVE if case.segmentation_ids else TargetCompleteness.MISSING)
    root = create(c, tmp_path, (DatasetCaseSelection(case.case_id, completeness),))
    package = root.publish(c.batch.store)
    doc = ProjectSerializer.load(package.cases[0].checkpoint_path)
    for source in doc.sources:
        original = Path(source.path)
        if original.exists():
            original.rename(original.with_name(original.name + '.hidden'))
    before = inventory(package.root)
    def forbidden(*args, **kwargs):
        pytest.fail('AI Experiment import must not create a BatchStore')
    monkeypatch.setattr(BatchStore, '__init__', forbidden)
    imported = import_portable_dataset(root.root)
    assert imported.snapshot == package.snapshot
    assert imported.path == package.root
    assert imported.package_schema_version == 4
    assert imported.snapshot.cases[0].patient_group_id is None
    assert imported.snapshot.metadata['cases'][0]['workflow_state'] == 'saved'
    assert len(imported.snapshot.cases[0].inputs) == len(case.bindings)
    assert len(imported.snapshot.metadata['cases'][0]['segmentations']) == len(case.segmentation_ids)
    assert imported.locations == tuple((p.checkpoint_path, p.source_paths) for p in package.cases)
    assert verify_portable_dataset(imported) == imported
    assert inventory(package.root) == before
    with pytest.raises(FrozenInstanceError):
        imported.path = tmp_path
    with pytest.raises(TypeError):
        imported.snapshot.metadata['cases'][0]['case_name'] = 'Changed'


def test_metadata_provenance_and_pinned_version_survive_batch_changes(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    category, scalar = setup_fields(store)
    case = store.set_case_fields(case.case_id, {scalar.field_id: 0}, user=c.current_user,
                                expected_checkpoint=case.current.file_id)
    store.add_comment(case.case_id, 'Research note', user=c.current_user)
    root = create(c, tmp_path, (selection(case, field_ids=(category.field_id, scalar.field_id)),))
    v1 = root.publish(store)
    imported = import_portable_dataset(root.root)
    detail = imported.snapshot.metadata['cases'][0]
    assert imported.snapshot.dataset_id == v1.snapshot.dataset_id
    assert imported.snapshot.content_sha256 == v1.snapshot.content_sha256
    assert imported.snapshot.cases[0].case_id == v1.snapshot.cases[0].case_id
    assert detail['comments'][0]['body'] == 'Research note'
    assert detail['case_fields'][1]['value'] == 0
    assert detail['case_fields'][1]['recorded_by']['user_id'] == c.current_user.user_id
    assert detail['checkpoint_history'] and detail['geometry_readiness']
    assert imported.manifest_sha256 == v1.manifest_sha256
    root.new_draft(store, 1)
    root.remove_cases(store, (case.case_id,))
    changed = store.set_case_fields(case.case_id, {scalar.field_id: 5}, user=c.current_user,
                                   expected_checkpoint=case.current.file_id)
    root.add_cases(store, (selection(changed, field_ids=(category.field_id, scalar.field_id)),))
    v2 = root.publish(store)
    assert verify_portable_dataset(imported) == imported
    assert imported.snapshot.revision == 1 and detail['case_fields'][1]['value'] == 0
    assert import_portable_dataset(root.root).snapshot == v2.snapshot


@pytest.mark.parametrize('schema', (1, 2, 3))
def test_legacy_portable_packages_remain_loadable(schema, tmp_path):
    c, path, snapshot, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'legacy', c.current_user)
    manifest_path = package.root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['schema_version'] = schema
    if schema == 1:
        for item in manifest['cases']:
            (package.root / item.pop('case_record')).unlink()
            item.pop('case_record_sha256')
        manifest['files'] = [f for f in manifest['files'] if f['kind'] != 'case_record']
    elif schema == 2:
        for item in manifest['cases']:
            record_path = package.root / item['case_record']
            record = json.loads(record_path.read_text())
            record['schema_version'] = 1
            record.pop('geometry_readiness'); record.pop('geometry_associations')
            raw = json.dumps(record).encode(); record_path.write_bytes(raw)
            item['case_record_sha256'] = sha256(raw).hexdigest()
            file = next(f for f in manifest['files'] if f['path'] == item['case_record'])
            file.update(size=len(raw), sha256=item['case_record_sha256'])
    manifest_path.write_text(json.dumps(manifest))
    before = inventory(package.root)
    imported = import_portable_dataset(package.root)
    assert imported.snapshot == snapshot and imported.package_schema_version == schema
    assert verify_portable_dataset(imported) == imported
    assert inventory(package.root) == before


def test_moved_input_reimports_and_changes_require_explicit_import(tmp_path):
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    moved = tmp_path / 'moved.piridataset'; package.root.rename(moved)
    imported = import_portable_dataset(moved)
    manifest_path = moved / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    # A valid privacy-notice edit changes the manifest without changing voxel data.
    manifest['privacy_notice'] += ' Research copy.'
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='identity or manifest changed'):
        verify_portable_dataset(imported)
    imported = import_portable_dataset(moved)
    source = imported.locations[0][1][0][1]
    source.write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='changed'):
        verify_portable_dataset(imported)


def test_import_cancellation_does_not_publish_or_mutate(tmp_path):
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    before = inventory(package.root); cancel = Event(); cancel.set()
    with pytest.raises(ValueError, match='[Cc]ancel'):
        import_portable_dataset(package.root, cancel)
    assert inventory(package.root) == before


def test_cancellation_during_final_verification_does_not_handoff(tmp_path, monkeypatch):
    from piriview.batch import package as reader
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    before = inventory(package.root); cancel = Event()
    original = reader.open_dataset_package
    def cancelled_after_decode(*args):
        verified = original(*args)
        cancel.set()
        return verified
    monkeypatch.setattr(reader, 'open_dataset_package', cancelled_after_decode)
    with pytest.raises(ValueError, match='[Cc]ancel'):
        import_portable_dataset(package.root, cancel)
    assert inventory(package.root) == before


def test_fresh_process_import_requires_neither_ui_nor_ml_runtime(tmp_path):
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    script = '''
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == p or fullname.startswith(p + '.') for p in
               ('PySide6', 'piriview.ui', 'piriview.app', 'torch', 'nnunetv2')):
            raise AssertionError('Forbidden workspace/runtime import: ' + fullname)
sys.meta_path.insert(0, Block())
from piriview.ai.experiments import import_portable_dataset, verify_portable_dataset
from piriview.batch.storage import BatchStore
def forbidden(*args, **kwargs):
    raise AssertionError('BatchStore constructed')
BatchStore.__init__ = forbidden
data = import_portable_dataset(sys.argv[1])
assert verify_portable_dataset(data) == data
assert data.snapshot.cases
'''
    env = dict(os.environ)
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-c', script, str(package.root)], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
