"""Organised native-grid exports using the existing scalar and label writers."""
from contextlib import contextmanager
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.imaging.models import DicomSeriesDescriptor, LoadedImageDataset
from piriview.project.export_names import ExportNames
from piriview.project.service import capture_source_records, prepare_workspace, restore_source
from piriview.imaging.dicom_loader import load_dicom_series
from piriview.project.serializer import checked_mask_dtypes
from piriview.core.provenance import ProjectProvenance
from piriview.project.sources import SourceResolver, hash_file
from piriview.segmentation.exporting import export_labelmap
from piriview.segmentation.training_export import _write_scalar


def _cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise ValueError('Export cancelled; no output folder was published')


@contextmanager
def new_export_folder(destination):
    """Stage one complete export and never replace an existing destination."""
    target = Path(destination).expanduser().absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError('Choose a new export folder; replacement is not supported')
    if not target.parent.is_dir():
        raise FileNotFoundError('Choose an existing parent folder')
    with tempfile.TemporaryDirectory(prefix='.piriview-export-', dir=target.parent) as temporary:
        stage = Path(temporary)
        yield stage
        if target.exists() or target.is_symlink():
            raise FileExistsError('The export destination appeared during export')
        os.rename(stage, target)


def _json(path, record):
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def _verify_nifti(path, values, affine, cancel, *, label_value=None):
    import nibabel as nib
    image = nib.load(path, keep_file_open=True)
    try:
        expected = (np.diag([-1., -1., 1., 1.]) @ affine).astype(np.float32)
        if image.shape != tuple(reversed(values.shape)) or not np.allclose(image.affine, expected, rtol=0, atol=1e-6):
            raise ValueError('Exported file geometry differs from its original grid')
        for z in range(values.shape[0]):
            _cancelled(cancel)
            source = values[z] if label_value is None else values[z] == label_value
            if not np.array_equal(np.asarray(image.dataobj[:, :, z]).T, source, equal_nan=True):
                raise ValueError('Exported file did not preserve original voxel values')
    finally:
        del image


def write_case_files(document, resolver, folder, *, channels=None, context=None,
                     include_names=False, binary_masks=False, cancel=None):
    """Export every original image and mask independently, without resampling."""
    _cancelled(cancel)
    prepared = prepare_workspace(document, resolver)

    def datasets():
        for record in document.series:
            descriptor = record.descriptor
            if isinstance(descriptor, FusionSeriesDescriptor) or (
                    isinstance(descriptor, FileSeriesDescriptor) and descriptor.kind == ImageKind.SEGMENTATION):
                continue
            _cancelled(cancel)
            yield prepared.imaging.loaded_dataset(descriptor.dataset_id) or prepared.imaging.load_series(descriptor.dataset_id)

    result = _write_native_case(datasets(), document.masks, document.links, folder, channels=channels,
        context=context, include_names=include_names, binary_masks=binary_masks, cancel=cancel)
    if resolver.resolve():
        raise ValueError('Original image files changed during export')
    return result


def _write_native_case(datasets, labelmaps, links, folder, *, channels, context, include_names, binary_masks, cancel):
    folder = Path(folder)
    folder.mkdir()
    channels = channels or {}
    images, masks, files = [], [], {}
    image_names = ExportNames()
    for dataset in datasets:
        _cancelled(cancel)
        if not isinstance(dataset, LoadedImageDataset) or dataset.mpr_geometry is None:
            raise ValueError('Native NIfTI export requires regular scalar images; colour/irregular images are unsupported')
        geometry = dataset.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        if not np.isfinite(affine).all() or abs(np.linalg.det(affine[:3, :3])) < 1e-12:
            raise ValueError('Source image has invalid export geometry')
        generic = f'image_{len(images)+1:03d}'
        stem = image_names.reserve(dataset.description, generic) if include_names else generic
        relative = f'images/{stem}.nii.gz'
        if not images:
            (folder / 'images').mkdir()
        if (folder / relative).exists():
            raise FileExistsError(f'Image export filename already exists: {relative}')
        _write_scalar(folder / relative, dataset.volume, affine)
        _verify_nifti(folder / relative, dataset.volume, affine, cancel)
        files[relative] = hash_file(folder / relative, cancel)
        calibration = getattr(dataset, 'quantitative_calibration', None)
        images.append(dict(dataset_id=dataset.dataset_id, file=relative,
            channel=channels.get(dataset.dataset_id), shape_zyx=list(dataset.volume.shape),
            affine_lps_mm=affine.tolist(), modality=dataset.modality,
            name=dataset.description if include_names else f'Image {len(images)+1}',
            pet_units=asdict(dataset.pet_units) if dataset.pet_units is not None else None,
            calibration=calibration.record() if calibration else None))
        if dataset.dicom_hu_conflict:
            images[-1]['ct_hu_conflict'] = dataset.dicom_hu_conflict
        if dataset.value_semantics.quantity == 'mass_density' or dataset.value_semantics.legacy_unvalidated:
            images[-1]['value_semantics'] = asdict(dataset.value_semantics)
        if dataset.masked_metadata:
            metadata = dataset.masked_metadata
            if not include_names:
                metadata = dict(metadata, description=images[-1]['name'], labels=[
                    dict(label, name=f'Segment {label["value"]}') for label in metadata['labels']])
                if metadata.get('copied_segmentation'):
                    copied = metadata['copied_segmentation']
                    metadata['copied_segmentation'] = dict(copied,name='Copied segmentation',labels=[
                        dict(label,name=f'Segment {label["value"]}') for label in copied['labels']])
            images[-1]['masked_volume'] = metadata
            images[-1]['value_semantics'] = asdict(dataset.value_semantics)
            images[-1]['validity'] = 'finite numerical samples; NaN excluded'
    image_files = {item['dataset_id']: item['file'] for item in images}
    # Reserve all multiclass names first so an optional binary cannot take one.
    mask_names = ExportNames()
    named_masks = []
    for index, original in enumerate(labelmaps, 1):
        _cancelled(cancel)
        generic = f'segmentation_{index:03d}'
        stem = mask_names.reserve(original.name, generic) if include_names else generic
        named_masks.append((original, stem))
    for index, (original, stem) in enumerate(named_masks, 1):
        _cancelled(cancel)
        mask = original if include_names else replace(original, name=f'Segmentation {index}', labels=tuple(
            replace(label, name=f'Segment {label.value}') for label in original.labels))
        relative = f'segmentations/{stem}.nii.gz'
        if index == 1:
            (folder / 'segmentations').mkdir()
        result = export_labelmap(mask, folder / relative)
        _verify_nifti(result.path, mask.values, mask.affine, cancel)
        outputs = [result.path, *result.companion_paths]
        binaries = []
        if binary_masks:
            for label in mask.labels:
                _cancelled(cancel)
                binary_stem = (mask_names.binary(stem, label.name, label.value) if include_names
                               else f'{stem}_label_{label.value}')
                binary = export_labelmap(mask, folder / f'segmentations/{binary_stem}.nii.gz',
                                         label_value=label.value)
                _verify_nifti(binary.path, mask.values, mask.affine, cancel, label_value=label.value)
                outputs.extend((binary.path, *binary.companion_paths))
                binaries.append(dict(source_label_value=label.value, output_label_value=1,
                                     source_label_id=label.label_id, name=label.name,
                                     labels_file=binary.companion_paths[0].relative_to(folder).as_posix(),
                                     file=binary.path.relative_to(folder).as_posix()))
        for path in outputs:
            files[path.relative_to(folder).as_posix()] = hash_file(path, cancel)
        masks.append(dict(segmentation_id=mask.segmentation_id, file=relative,
            labels_file=result.companion_paths[0].relative_to(folder).as_posix(),
            name=mask.name,
            shape_zyx=list(mask.values.shape), affine_lps_mm=mask.affine.tolist(),
            reference_dataset_id=mask.target_dataset_id,
            association=mask.association, created_by=asdict(mask.created_by),
            geometry_repair_provenance=asdict(mask.geometry_provenance) if mask.geometry_provenance else None,
            reference_image=image_files.get(mask.target_dataset_id),
            reference_image_exported=mask.target_dataset_id in image_files,
            associations=[dict(dataset_id=a.target_dataset_id, image=image_files.get(a.target_dataset_id),
                               label_values=a.label_values, image_exported=a.target_dataset_id in image_files)
                          for a in mask.image_associations],
            labels=[dict(value=label.value, label_id=label.label_id, name=label.name,
                         color=label.color, visible=label.visible, locked=label.locked, origin=label.origin, created_by=asdict(label.created_by),
                         last_edited_by=asdict(label.last_edited_by) if label.last_edited_by else None)
                    for label in mask.labels],
            prediction_provenance=mask.prediction_provenance.to_dict() if mask.prediction_provenance else None,
            binary_masks=binaries))
    if not images and not masks:
        raise ValueError('The project has no original images or segmentations to export')
    _cancelled(cancel)
    from piriview import __version__
    manifest = dict(format='PiriView image and segmentation export', schema_version=1,
        application_version=__version__, value_policy='Original loaded scalar values and native mask grids; no resampling or display transforms',
        association_policy='Associations identify membership; differing grids or linked coordinates are not an aligned training pair',
        reference_policy='Export does not promote predictions or unreviewed annotations to training references',
        names_included=include_names, context=context or {}, images=images, segmentations=masks,
        coordinate_links=[asdict(link) for link in links], sha256=files)
    _json(folder / 'case_manifest.json', manifest)
    return manifest


def eligible_images(imaging):
    """Known regular scalar sources and lazy DICOM series pending pixel validation."""
    loaded = {item.dataset_id: item for item in imaging.datasets}
    eligible = []
    for descriptor in imaging.descriptors:
        dataset = loaded.get(descriptor.dataset_id)
        if dataset is None:
            if isinstance(descriptor, DicomSeriesDescriptor) and descriptor.instances:
                eligible.append(descriptor)
        elif isinstance(dataset, LoadedImageDataset) and dataset.mpr_geometry is not None:
            if isinstance(descriptor, DicomSeriesDescriptor) or (
                    isinstance(descriptor, FileSeriesDescriptor) and descriptor.kind == ImageKind.SCALAR):
                eligible.append(descriptor)
    return eligible


def available_image_ids(imaging, cancel=None):
    """Check source presence for the dialog without decoding or hashing images."""
    available = set()
    for descriptor in eligible_images(imaging):
        paths = ((descriptor.source_path,) if isinstance(descriptor, FileSeriesDescriptor)
                 else (item.path for item in descriptor.instances))
        for path in paths:
            _cancelled(cancel)
            try:
                if not Path(path).is_file():
                    break
            except OSError:
                break
        else:
            available.add(descriptor.dataset_id)
    return available


def _selected(ids, available, kind):
    result = set(available) if ids is None else set(ids)
    if not result.issubset(available):
        raise ValueError(f'Selected {kind} is unavailable or ineligible for native export')
    return result


def export_project_files(capture, destination, *, image_ids=None, segmentation_ids=None,
                         include_names=False, binary_masks=False, cancel=None):
    """Export a stable-ID subset of the captured workspace. None selects all of that kind."""
    _cancelled(cancel)
    images = eligible_images(capture.imaging)
    image_ids = _selected(image_ids, {d.dataset_id for d in images}, 'image')
    segmentation_ids = _selected(segmentation_ids, {m.segmentation_id for m in capture.masks}, 'segmentation')
    if not image_ids and not segmentation_ids:
        raise ValueError('Choose at least one image or segmentation to export')
    descriptors = [d for d in images if d.dataset_id in image_ids]
    masks = [m for m in capture.masks if m.segmentation_id in segmentation_ids]
    checked_mask_dtypes(masks)
    if not isinstance(capture.project_provenance, ProjectProvenance):
        raise ValueError('Project export requires authenticated authorship')
    endpoints = image_ids | {m.target_dataset_id for m in masks}
    endpoints.update(a.target_dataset_id for m in masks for a in m.image_associations)
    links = [v for v in capture.imaging.links if {v.first_dataset_id, v.second_dataset_id} <= endpoints]

    with new_export_folder(destination) as stage:
        sources, records = capture_source_records(descriptors, capture.imaging.datasets, stage, cancel=cancel)
        paths = {v.key: v.path for v in sources}

        def datasets():
            for record in records:
                _cancelled(cancel)
                descriptor, loaded = restore_source(record, paths, {}, {}, cancel=cancel)
                yield loaded if loaded is not None else load_dicom_series(descriptor, cancel=cancel)

        _write_native_case(datasets(), masks, links, stage / 'case_001', channels=None,
            context={'project_provenance': asdict(capture.project_provenance)},
            include_names=include_names, binary_masks=binary_masks, cancel=cancel)
        if SourceResolver(sources, stage, cancel=cancel).resolve():
            raise ValueError('Original image files changed during export')
        _cancelled(cancel)
    return Path(destination).absolute()
