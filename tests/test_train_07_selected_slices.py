"""Bounded selected-slice metadata and extraction contracts."""

import json
from hashlib import sha256
from types import SimpleNamespace
from dataclasses import replace
from uuid import uuid4

import numpy as np
import nibabel as nib
import pytest

from piriview.ai.training.selected_slices import parse_slice, extract_slice
from piriview.app.slice_metadata import serialize_slice_metadata
from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.file_loader import load_file, image_dataset
from piriview.batch.models import CaseFieldDefinition
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
from piriview.batch.package import export_dataset_package
from piriview.ai.experiments import import_portable_dataset
from piriview.ai.experiments import ExperimentConfiguration, ExperimentState
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import NNUNetTrainingSettings, build_single_model_pipeline, read_single_model_pipeline
from piriview.ai.contracts import TargetCompleteness
from piriview.ai.contracts import ModelPackage
from piriview.ai.execution.preflight import component_problems, metadata_problems
from piriview.ai.postprocessing import PostprocessingRecipe, PostprocessingOperation, apply_array
from test_ai_execution_preflight import fixture_payload
from test_ai_prediction import source
from test_train_02a import _runtime
from test_train_05 import representation
from test_train_04 import app, dispose  # noqa: F401
from test_batch_experiment import dataset


def fixture():
    geometry = VolumeGeometry((10., -20., 30.), (0., 0., 4.), (0., 2., 0.), (3., 0., 0.))
    image = SimpleNamespace(shape=(4, 5, 6), mpr_geometry=geometry)
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    affine[:3, 3] = geometry.origin
    return image, affine


@pytest.mark.parametrize("axis,index", [("axial", 2), ("coronal", 3), ("sagittal", 1)])
def test_parse_and_exact_aligned_extraction(axis, index):
    image, affine = fixture()
    text = serialize_slice_metadata(image, case_id="case-1", case_name="Anev_05",
        image_id="CT", content_sha256="image-sha", axis=axis, index=index)
    item = parse_slice(text, case_id="case-1", field_id="field-1", image_id="CT",
        source_sha256="image-sha", shape=image.shape, affine=affine)
    array = np.arange(120, dtype=np.float32).reshape(image.shape)
    labels = (array % 3).astype(np.uint16)
    labels[0, 0, 0] = 2
    labels[index if axis == "axial" else 0, index if axis == "coronal" else 0,
           index if axis == "sagittal" else 0] = 255
    image2d, label2d = extract_slice(array, item, affine=affine,
                                     segmentation=labels, target_affine=affine)
    axis_number = ("axial", "coronal", "sagittal").index(axis)
    assert np.array_equal(image2d, np.take(array, index, axis=axis_number))
    assert np.array_equal(label2d, np.take(labels, index, axis=axis_number))
    assert label2d.dtype == labels.dtype
    assert 255 in label2d


def test_invalid_source_geometry_and_metadata_block():
    image, affine = fixture()
    raw = serialize_slice_metadata(image, case_id="case-1", case_name="Anev_05",
        image_id="CT", content_sha256="image-sha", axis="axial", index=2)
    kwargs = dict(case_id="case-1", field_id="field-1", image_id="CT",
                  source_sha256="image-sha", shape=image.shape, affine=affine)
    for key, wrong in (("case_id", "other"), ("image_id", "PET"),
                       ("source_sha256", "other")):
        with pytest.raises(ValueError):
            parse_slice(raw, **{**kwargs, key: wrong})
    for data in ("{", json.dumps({**json.loads(raw), "schema": "piriview.slice_metadata.v2"})):
        with pytest.raises(ValueError):
            parse_slice(data, **kwargs)
    changed = json.loads(raw)
    changed["slice"]["index"] = 400
    with pytest.raises(ValueError):
        parse_slice(json.dumps(changed), **kwargs)
    shifted = affine.copy()
    shifted[0, 3] += 1
    with pytest.raises(ValueError):
        parse_slice(raw, **{**kwargs, "affine": shifted})


def _selected_dataset(tmp_path, *, invalid=False, axis="axial", empty_case=False):
    controller, _, original, options = dataset(tmp_path)
    store = controller.batch.store
    fields = tuple(CaseFieldDefinition(uuid4().hex, f"Selected slice {n}", "text") for n in (1, 2))
    store.update_definition(replace(store.catalogue.definition, case_fields=fields))
    for case_index, (record, detail) in enumerate(zip(original.cases, original.metadata["cases"])):
        case_id = detail["batch_case_id"]
        source = detail["inputs"][0]
        image = image_dataset(load_file(tmp_path / f"image{case_index}.nii")[0])
        values = {field.field_id: serialize_slice_metadata(image, case_id=case_id,
            case_name=detail["case_name"], image_id=source["channel_id"],
            content_sha256=source["content_sha256"], axis=axis, index=n)
            for n, field in enumerate(fields)}
        if invalid and record == original.cases[0]:
            values[fields[1].field_id] = '{bad'
        if empty_case and record == original.cases[0]:
            values = {field.field_id: "" for field in fields}
        case = store.catalogue.case(case_id)
        store.set_case_fields(case_id, values, user=controller.current_user,
                              expected_checkpoint=case.current.file_id)
        store.review_case(case_id, "ready", controller.current_user)
    path, snapshot = create_dataset_snapshot(store, tuple(DatasetCaseSelection(
        detail["batch_case_id"], TargetCompleteness.COMPLETE_POSITIVE,
        field_ids=tuple(f.field_id for f in fields)) for detail in original.metadata["cases"]),
        controller.current_user, tmp_path / "selected.piridataset.json", "selected-test")
    package = export_dataset_package(path, store, tmp_path / "portable-selected", controller.current_user)
    imported = import_portable_dataset(package.root)
    options = replace(options, recipe=replace(options.recipe, normalization="training_zscore",
                                                augmentation="none"))
    settings = NNUNetTrainingSettings(731, "SelectedTest", configuration="2d",
        output_directory=str(tmp_path / "output"), representation_mode="selected_slices",
        slice_field_ids=tuple("field:" + f.field_id for f in fields))
    return imported, options, settings


def test_selected_representation_stages_only_chosen_samples_and_case_split(tmp_path):
    imported, options, settings = _selected_dataset(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    backend = NNUNetBackendAdapter()
    workspace = backend.materialize(imported, pipeline)
    manifest = json.loads((workspace.root / "piriview_train_input.json").read_text())
    assert len(workspace.train_cases) == len(workspace.validation_cases) == 2
    assert len(manifest["case_mapping"]["case_samples"]) == 2
    assert len(list((workspace.raw / workspace.dataset_folder / "imagesTr").glob("*.nii.gz"))) == 4
    first = nib.load(str(workspace.raw / workspace.dataset_folder / "imagesTr" /
                         (workspace.train_cases[0] + "_0000.nii.gz")))
    reference = nib.load(str(workspace.raw / workspace.dataset_folder / "labelsTr" /
                             (workspace.train_cases[0] + ".nii.gz")))
    assert first.shape == reference.shape == (3, 4, 1)
    assert np.allclose(first.affine, reference.affine)
    assert set(np.unique(np.asanyarray(reference.dataobj))) <= {0, 1}
    assert set(workspace.train_cases).isdisjoint(workspace.validation_cases)
    preprocessed = workspace.preprocessed / workspace.dataset_folder
    preprocessed.mkdir(parents=True)
    backend.write_split(workspace, settings)
    split = json.loads((preprocessed / "splits_final.json").read_text())[0]
    assert set(split["train"]) == set(workspace.train_cases)
    assert set(split["val"]) == set(workspace.validation_cases)
    assert backend.materialize(imported, pipeline).root == workspace.root
    assert backend.preprocessing_fingerprint(imported, pipeline, "2.8.1") != backend.preprocessing_fingerprint(
        imported, build_single_model_pipeline(imported, options,
            replace(settings, representation_mode="whole_volume", slice_field_ids=())), "2.8.1")


def test_nonempty_invalid_selected_metadata_blocks_staging(tmp_path):
    imported, options, settings = _selected_dataset(tmp_path, invalid=True)
    with pytest.raises(ValueError, match="Selected slice 2.*valid JSON"):
        NNUNetBackendAdapter().materialize(imported,
            build_single_model_pipeline(imported, options, settings))


@pytest.mark.parametrize("kwargs, message", [({"axis": "coronal"}, "axial source slices only"),
                                               ({"empty_case": True}, "no valid selected slices")])
def test_unsupported_or_empty_selected_case_blocks(tmp_path, kwargs, message):
    imported, options, settings = _selected_dataset(tmp_path, **kwargs)
    with pytest.raises(ValueError, match=message):
        NNUNetBackendAdapter().materialize(imported,
            build_single_model_pipeline(imported, options, settings))


def test_selected_settings_roundtrip_and_clone_preserve_source_fields(tmp_path):
    imported, options, settings = _selected_dataset(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.configure_single_model(settings)
    saved = state.configuration.to_dict()
    reopened = ExperimentConfiguration.from_dict(saved, dataset=imported)
    assert read_single_model_pipeline(reopened.pipeline)[2] == settings
    assert settings.slice_field_ids == read_single_model_pipeline(reopened.pipeline)[2].slice_field_ids


def test_training_setup_reopens_selected_fields_and_validated_counts(app, tmp_path):  # noqa: F811
    from piriview.ai.training.local_engine import LocalNNUNetEngine
    from piriview.ai.training.service import TrainingExecutionService
    from piriview.ui.ai_experiment import AIExperimentDialog

    imported, options, settings = _selected_dataset(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.configure_single_model(settings)
    representation(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    execution = TrainingExecutionService(engine.runtime_service, engine=engine)
    dialog = AIExperimentDialog(state=state, execution_service=execution)
    dialog._execution_timer.stop()
    try:
        view = dialog.training_setup_view
        assert view.representation.currentData() == "selected_slices"
        assert len(view._slice_checks) == 2 and all(check.isChecked() for check in view._slice_checks)
        assert "2 slices" in view.slice_summary.text()
        view._slice_checks[0].setChecked(False)
        assert view.dirty and "Unsaved changes" in view.unsaved.text()
        assert read_single_model_pipeline(state.pipeline)[2].slice_field_ids == settings.slice_field_ids
    finally:
        dialog.training_setup_view.dirty = False
        dispose(dialog, app)


def test_selected_package_preflight_and_explicit_inference_binding():
    payload, plans, dataset_json = fixture_payload()
    component = payload["components"][0]
    component["adapter"].update(configuration="2d", representation_mode="selected_slices",
                                slice_metadata_schema="piriview.slice_metadata.v1")
    component["inputs"][0]["spatial_dimensions"] = 2
    component["outputs"][0].update(spatial_dimensions=2, coverage="single_slice")
    plans["configurations"]["2d"] = plans["configurations"].pop("3d_fullres")
    plans["configurations"]["2d"]["patch_size"] = [8, 8]
    for role in ("plans", "dataset_metadata"):
        data = b"fixture"
        component["artifacts"].append(dict(artifact_id="segment." + role, role=role,
            path=role + ".json", size_bytes=len(data), sha256=sha256(data).hexdigest()))
    model = ModelPackage.from_dict(payload).components[0]
    assert not component_problems(model)
    assert not metadata_problems(model, plans, dataset_json)
    dataset_json["labels"]["ignore"] = 2
    assert not metadata_problems(model, plans, dataset_json)
    with pytest.raises(ValueError, match="Bind a PiriView"):
        source(slice_index=1).validate(component)
    valid = source(slice_index=1)
    affine = np.asarray(valid.snapshot.affine).reshape(4, 4)
    geometry = VolumeGeometry(tuple(affine[:3, 3]), tuple(affine[:3, 2]),
                              tuple(affine[:3, 1]), tuple(affine[:3, 0]))
    metadata = serialize_slice_metadata(SimpleNamespace(shape=valid.snapshot.values.shape,
        mpr_geometry=geometry), case_id="case-1", case_name="Case 1", image_id="CT",
        content_sha256="a" * 64, axis="axial", index=1)
    valid = replace(valid, slice_field_id="field-1", slice_metadata=metadata,
                    slice_case_id="case-1", slice_image_id="CT", slice_image_sha256="a" * 64)
    valid.validate(component)
    assert valid.spatial().values.shape == (1, 4, 5)
    component["inputs"][0]["channels"][0].update(name="PiriViewZScore_image",
        quantity="intensity", unit="unspecified")
    valid.validate(component)
    with pytest.raises(ValueError, match="different source image"):
        replace(valid, slice_image_sha256="b" * 64).validate(component)


def test_selected_2d_postprocessing_operates_only_within_plane():
    array = np.zeros((6, 6), dtype=np.uint16)
    array[1:4, 1:4] = 1
    array[5, 5] = 1
    recipe = PostprocessingRecipe((PostprocessingOperation("segmentation", (1,)),))
    assert apply_array(array, recipe, "segmentation").shape == array.shape
    assert apply_array(array, recipe, "segmentation")[5, 5] == 0
    from piriview.ai.contracts.package import PortSpec
    output = PortSpec.from_dict(dict(name="segmentation", kind="labelmap", required=True,
        spatial_dimensions=2, geometry="same_as:image", coverage="single_slice",
        labels=[dict(value=0, name="background"), dict(value=1, name="Lesion")]), "/output")
    incompatible = PostprocessingRecipe((PostprocessingOperation("segmentation", (1,),
        operation_id="remove_small_components",
        parameters={"connectivity": "face", "threshold": .2, "unit": "mL"}),))
    with pytest.raises(ValueError):
        incompatible.validate_outputs((output,))
