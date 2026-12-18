"""TRAIN-06 Text transport and source-aligned slice interchange."""

from dataclasses import asdict, replace
import json
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.ai.contracts.task import TaskVariable, discover_variables
from piriview.ai.training_models import TaskPortCapability
from piriview.ai.experiments import import_portable_dataset
from piriview.app.slice_metadata import serialize_slice_metadata
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot, load_dataset_snapshot
from piriview.batch.assignment_gather import _fields
from piriview.batch.models import CaseFieldDefinition, CaseFieldValue, decode, encode
from piriview.batch.package import export_dataset_package
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, UserIdentity
from piriview.imaging.geometry import VolumeGeometry
from test_batch import setup_batch, register


def test_text_field_saved_portable_and_discovered_without_parsing(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    field = CaseFieldDefinition(uuid4().hex, 'Selected slice 1', 'text')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    json_text = json.dumps({'schema': 'piriview.slice_metadata.v1',
                            'note': 'Grøn, "æble" مرحبا'}, ensure_ascii=False, indent=2)
    values = ('Grøn æble\nمرحبا', json_text, '', 'x' * 9000)
    for value in values:
        case = store.catalogue.case(case.case_id)
        case = store.set_case_fields(case.case_id, {field.field_id: value},
            user=owner.current_user, expected_checkpoint=case.current.file_id)
        assert case.current.fields[0].value == value
        assert decode(encode(store.catalogue)).case(case.case_id).current.fields[0].value == value
    reopened = BatchStore.open(store.path, user=owner.current_user)
    assert reopened.catalogue.case(case.case_id).current.fields[0].value == values[-1]
    case = store.set_case_fields(case.case_id, {field.field_id: values[1]},
        user=owner.current_user, expected_checkpoint=case.current.file_id)
    store.review_case(case.case_id, 'finalized', owner.current_user)
    path, snapshot = create_dataset_snapshot(store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.PARTIAL,
                              field_ids=(field.field_id,)),), owner.current_user,
        tmp_path / 'text.piridataset.json', 'text-dataset')
    assert load_dataset_snapshot(path).metadata['cases'][0]['case_fields'][0]['value'] == values[1]
    package = export_dataset_package(path, store, tmp_path / 'portable-text', owner.current_user)
    assert import_portable_dataset(package.root).snapshot.metadata['cases'][0]['case_fields'][0]['value'] == values[1]
    variable = next(v for v in discover_variables(snapshot) if v.variable_id == 'field:' + field.field_id)
    assert (variable.name, variable.value_type) == ('Selected slice 1', 'text')
    case = store.set_case_fields(case.case_id, {field.field_id: None},
        user=owner.current_user, expected_checkpoint=case.current.file_id)
    assert case.current.fields == ()
    store.review_case(case.case_id, 'finalized', owner.current_user)
    empty_path, _ = create_dataset_snapshot(store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.PARTIAL,
                              field_ids=(field.field_id,)),), owner.current_user,
        tmp_path / 'unset.piridataset.json', 'text-unset')
    assert load_dataset_snapshot(empty_path).metadata['cases'][0]['case_fields'][0]['value'] is None
    with pytest.raises(ValueError):
        CaseFieldValue(field.field_id, 'x' * 262145, case.checkpoints[-1].saved_by)


@pytest.mark.parametrize('axis,index,count', [('axial', 3, 4), ('coronal', 1, 5), ('sagittal', 0, 6)])
def test_slice_metadata_world_geometry_and_index(axis, index, count):
    geometry = VolumeGeometry((10., -20., 30.), (0., 0., 4.), (0., 2., 0.), (3., 0., 0.))
    image = SimpleNamespace(shape=(4, 5, 6), mpr_geometry=geometry)
    raw = serialize_slice_metadata(image, case_id='case-1', case_name='Anev_05',
        image_id='CT', content_sha256='abc', axis=axis, index=index)
    data = json.loads(raw)
    assert data['schema'] == 'piriview.slice_metadata.v1'
    assert data['source']['case_id'] == 'case-1'
    assert data['source']['image_id'] == 'CT'
    assert len(data['source']['geometry_sha256']) == 64
    assert data['slice']['index_base'] == 0
    assert data['slice']['count'] == count
    assert data['slice']['normalized_position'] == index / (count - 1)
    coordinates = [1.5, 2., 2.5]
    coordinates[('axial', 'coronal', 'sagittal').index(axis)] = index
    assert data['slice']['world_center_lps_mm'] == list(geometry.patient_point(*coordinates))
    assert serialize_slice_metadata(image, case_id='case-1', case_name='Anev_05',
        image_id='CT', content_sha256='abc', axis=axis, index=index) == raw
    with pytest.raises(ValueError):
        serialize_slice_metadata(image, case_id='case-1', case_name='Anev_05',
            image_id='CT', content_sha256='abc', axis=axis, index=count)


def test_collage_source_context_and_clipboard():
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QApplication
    from piriview.ui.viewport import ViewportWidget
    from piriview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    viewport = ViewportWidget(0)
    viewport.set_grayscale_image(np.ones((8, 8), dtype=np.uint8))
    viewport.show(); app.processEvents()
    requested = []
    viewport.slice_menu_requested.connect(lambda cell, pos: requested.append(cell))
    point = viewport.image_label.pos() + viewport.image_label.rect().center()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point))
    viewport.contextMenuEvent(event)
    assert requested == [0]
    viewport._right_pan_dragged = True
    viewport.contextMenuEvent(event)
    assert requested == [0]
    fake_window = SimpleNamespace(statusBar=lambda: SimpleNamespace(showMessage=lambda *args: None))
    MainWindow._copy_slice_metadata(fake_window, '{"schema":"piriview.slice_metadata.v1"}')
    assert QApplication.clipboard().text() == '{"schema":"piriview.slice_metadata.v1"}'
    viewport.close(); viewport.deleteLater(); app.processEvents()


def test_controller_copies_bound_source_only(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    data = json.loads(owner.slice_metadata_for_cell(0))
    assert data['source']['case_id'] == case.case_id
    assert data['source']['case_name'] == case.name
    assert data['source']['image_id'] == case.bindings[0].channel_id
    assert data['slice']['axis'] == 'axial'
    assert data['slice']['count'] == owner.imaging.loaded_dataset(case.bindings[0].dataset_id).shape[0]
    with pytest.raises(ValueError, match='Assign a source image'):
        owner.slice_metadata_for_cell(1)


def test_batch_schema_dialog_offers_canonical_text(monkeypatch):
    from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit
    from piriview.ui.batch_workspace import CaseFieldSchemaDialog, Form

    app = QApplication.instance() or QApplication([])
    schema = CaseFieldSchemaDialog((), None)
    def enter(form):
        next(x for x in form.findChildren(QLineEdit) if x.accessibleName() == 'Field name').setText('Selected slice 1')
        kind = next(x for x in form.findChildren(QComboBox) if x.findData('text') >= 0)
        kind.setCurrentIndex(kind.findData('text'))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', enter)
    schema.add()
    assert len(schema.fields) == 1
    assert schema.fields[0].kind == 'text'
    schema.close(); schema.deleteLater(); app.processEvents()


def test_assignment_return_text_uses_same_project_schema():
    field = CaseFieldDefinition(uuid4().hex, 'Selected slice 1', 'text')
    raw = [{'field_id': field.field_id, 'value': '{"note":"æ,\n字"}',
            'recorded_by': asdict(Attribution.capture(UserIdentity('local:reviewer', 'Reviewer')))}]
    assert _fields(raw, {field.field_id}, {field.field_id: field})[field.field_id].value == raw[0]['value']
    raw[0]['value'] = 7
    with pytest.raises(ValueError, match='schema'):
        _fields(raw, {field.field_id}, {field.field_id: field})


def test_future_provider_may_declare_text_without_enabling_nnunet():
    variable = TaskVariable('field:selected', 'Selected slice 1', 'case_field', 'text')
    assert TaskPortCapability('case_field', value_types=('text',)).accepts(variable)
    assert not TaskPortCapability('case_field', value_types=('scalar',)).accepts(variable)
