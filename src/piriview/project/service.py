"""Workspace persistence orchestration. Preparation never mutates live services."""
from copy import deepcopy
from piriview.vascular.models import VascularAnnotations
from piriview.vascular.service import VascularService, validate_sources
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
from piriview.core.slab import SlabMode
from piriview.core.workspace import WorkspacePresentation
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.dicom_loader import discover_dicom_paths, load_dicom_series
from piriview.imaging.file_loader import FileVolume, file_geometry, image_dataset, load_file
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference, ImageKind
from piriview.imaging.models import DicomSeriesDescriptor, LoadedImageDataset
from piriview.imaging.pet import is_pet_modality
from piriview.imaging.service import ImagingService
from piriview.imaging.spatial import nearest_slice
from piriview.imaging.workspace import ImagingWorkspace, dataset_fingerprint
from piriview.navigation.service import NavigationService
from piriview.segmentation.service import SegmentationService
from piriview.measurements import MeasurementService
from piriview.measurements.geometry import validate_measurement_sources
from piriview.project.model import ProjectDocument, SeriesRecord, SourceReference
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import SourceResolver, hash_file
from piriview.project.workspaces import WorkspaceState, prepare_workspace_views, WORKSPACE_DOMAINS
from piriview.three_d.service import ThreeDService
from piriview.three_d.models import SceneState
from piriview.core.provenance import ProjectProvenance, UserIdentity
from piriview.quantification.history import AnalysisArchive, verify_archive
from piriview.quantification.adapters import OwnerInputs


@dataclass
class ProjectSession:
    """Persistence location only; it owns no image/navigation/UI state."""
    path: str | None = None
    provenance: ProjectProvenance | None = None


@dataclass(frozen=True)
class WorkspaceCapture:
    imaging: ImagingWorkspace
    masks: tuple
    navigation: dict
    presentation: WorkspacePresentation
    measurements: tuple
    segment_selection: tuple | None = None
    three_d_scene: SceneState = field(default_factory=SceneState)
    project_provenance: ProjectProvenance | None = None
    analyses: AnalysisArchive = field(default_factory=AnalysisArchive)
    vascular_annotations: VascularAnnotations | None = None
    vascular_saved: VascularAnnotations | None = None
    workspace_state: WorkspaceState | None = None


@dataclass(frozen=True)
class PreparedWorkspace:
    imaging: ImagingService
    segmentation: SegmentationService
    navigation: NavigationService
    presentation: WorkspacePresentation
    measurements: MeasurementService
    three_d: ThreeDService
    project_provenance: ProjectProvenance
    analyses: AnalysisArchive = field(default_factory=AnalysisArchive)
    analysis_freshness: tuple = ()
    vascular: VascularService | None = None
    workspace_state: WorkspaceState | None = None


def capture_workspace(imaging, segmentation, navigation, presentation, measurements, three_d,
                      provenance, user: UserIdentity, analyses=AnalysisArchive(), vascular=None, workspace_state=None):
    if segmentation.stroke is not None or segmentation.contour_draft is not None:
        raise ValueError('Finish or cancel the current segmentation stroke before saving')
    if measurements.draft is not None:
        raise ValueError('Finish or cancel the current measurement edit before saving')
    if vascular is not None and (vascular.draft is not None or vascular.editing is not None):
        raise ValueError('Finish or cancel the vessel path drawing before saving')
    if not isinstance(user, UserIdentity):
        raise ValueError('Saving a project requires an authenticated user')
    provenance = ProjectProvenance.first_save(user) if provenance is None else provenance.saved_by(user)
    return WorkspaceCapture(imaging.workspace_snapshot(), segmentation.maps(), deepcopy(navigation.workspace_snapshot()),
                            WorkspacePresentation.from_dict(presentation.to_dict()), measurements.records(), segmentation.selected,
                            three_d.reconciled_state(imaging, segmentation), provenance, analyses,
                            vascular.annotations if vascular is not None else VascularAnnotations(provenance.project_id),
                            vascular.saved if vascular is not None else None, deepcopy(workspace_state))


def capture_source_records(descriptors, datasets, destination, *, cancel=None):
    """Bind original bytes and loaded value identities for the requested descriptors."""
    sources, by_path, records = [], {}, []
    loaded = {d.dataset_id: d for d in datasets}

    def reference(path):
        original = Path(path).expanduser().resolve()
        if original == destination:
            raise ValueError('A project cannot overwrite an original image')
        if str(original) not in by_path:
            size = original.stat().st_size
            digest = hash_file(original, cancel)
            if original.stat().st_size != size:
                raise ValueError('An image file changed during saving')
            try:
                relative = Path(os.path.relpath(original, destination.parent)).as_posix()
            except ValueError:  # different Windows drives
                relative = None
            item = SourceReference(f'source-{len(sources)}', str(original), relative, size, digest)
            by_path[str(original)] = item.key
            sources.append(item)
        return by_path[str(original)]

    for descriptor in descriptors:
        if isinstance(descriptor, DicomSeriesDescriptor):
            keys = tuple(reference(i.path) for i in descriptor.instances)
        elif isinstance(descriptor, FileSeriesDescriptor) and descriptor.kind != ImageKind.SEGMENTATION:
            keys = (reference(descriptor.source_path),)
        else:
            keys = ()
        dataset = loaded.get(descriptor.dataset_id)
        fingerprint = dataset_fingerprint(dataset) if dataset is not None else None
        calibration = getattr(dataset, 'quantitative_calibration', None)
        record_calibration = (calibration.record() if calibration else ()) if isinstance(dataset, LoadedImageDataset) else None
        records.append(SeriesRecord(descriptor, keys, fingerprint, record_calibration))
    return tuple(sources), tuple(records)


def save_workspace(capture, path):
    destination = Path(path).expanduser().resolve()
    sources, records = capture_source_records(capture.imaging.descriptors, capture.imaging.datasets, destination)
    if not isinstance(capture.project_provenance, ProjectProvenance):
        raise ValueError('Project capture is missing authenticated authorship')
    document = ProjectDocument(sources=tuple(sources), series=tuple(records), masks=capture.masks,
                               links=capture.imaging.links, navigation=capture.navigation,
                               ui_state=capture.presentation, measurements=capture.measurements,
                               segment_selection=capture.segment_selection, three_d_scene=capture.three_d_scene,
                               project_provenance=capture.project_provenance, analyses=capture.analyses,
                               vascular_annotations=capture.vascular_annotations or VascularAnnotations(capture.project_provenance.project_id),
                               workspace_state=capture.workspace_state)
    # Check originals against the displayed caches before replacing a previous
    # save. Decode one source at a time; never create a second complete workspace.
    paths = {source.key: source.path for source in sources}
    native = {m.native_view_id: m for m in capture.masks}
    for record in records:
        if not isinstance(record.descriptor, FusionSeriesDescriptor):
            restore_source(record, paths, native, {})
    check = SourceResolver(document.sources, destination)
    if check.resolve():
        raise ValueError('An original image changed during saving')
    segmentation = SegmentationService()
    segmentation.commit(capture.masks, replace_workspace=True)
    imaging = ImagingService.from_workspace(capture.imaging)
    prepare_navigation(imaging, segmentation, capture.navigation,
                       capture.presentation, capture.workspace_state, strict=True)
    validate_measurement_sources(imaging, capture.measurements)
    validate_sources(document.vascular_annotations, imaging)
    ThreeDService.restored(capture.three_d_scene, imaging, segmentation)
    return ProjectSerializer.save(document, destination)


def prepare_navigation(imaging, segmentation, payload, presentation, workspace_state, *, strict=False):
    """Stage required and optional views for disk loads or in-memory case return."""
    navigation = NavigationService.from_workspace(payload)
    _validate_workspace(imaging, segmentation, navigation, presentation)
    return prepare_workspace_views(imaging, segmentation, navigation, presentation,
                                   workspace_state, _validate_workspace, strict=strict)


def _validate_workspace(imaging, segmentation, navigation, presentation):
    if navigation.visible_cell_ids() != presentation.visible_cell_ids:
        raise ValueError('Collage presentation and navigation visibility disagree')
    if presentation.selected_series_id is not None and imaging.series_by_id(presentation.selected_series_id) is None:
        raise ValueError('Selected series is missing from the project')
    for mask in segmentation.maps():
        segmentation.validate_associations(mask, mask.image_associations)
        for identity in {mask.target_dataset_id} | {a.target_dataset_id for a in mask.image_associations}:
            descriptor = imaging.series_by_id(identity)
            dataset = imaging.load_series(identity) if descriptor is not None and not isinstance(descriptor, FusionSeriesDescriptor) else None
            if not isinstance(dataset, LoadedImageDataset) and not (identity == mask.native_view_id and isinstance(dataset, GridReference)):
                raise ValueError('A segmentation reference or image association is missing/invalid')
    for i in range(navigation.cell_count):
        context = navigation.context(i)
        if context is None:
            continue
        identity = context['dataset_id']
        descriptor = imaging.series_by_id(identity)
        if descriptor is None or context['series_index'] != imaging.series_index_by_id(identity):
            raise ValueError('Cell series identity/index does not match the catalog')
        dataset = imaging.load_reference(identity)
        fusion = isinstance(descriptor, FusionSeriesDescriptor)
        if (context.get('modality') != (descriptor.modality if fusion else dataset.modality)
                or (context.get('series_kind') == 'fusion') != fusion):
            raise ValueError('Cell display semantics do not match its source')
        counts = dict(zip(('axial', 'coronal', 'sagittal'), dataset.shape))
        if navigation.state(i).oblique is not None:
            from piriview.imaging.oblique import validate_stack
            validate_stack(dataset, navigation.state(i).oblique)
            counts['oblique'] = navigation.state(i).oblique.count
        indices = context['orientation_indices']
        if (context['slice_count'] != counts[context['orientation']]
                or any(index >= counts[axis] or axis != 'axial' and dataset.mpr_geometry is None for axis, index in indices.items())):
            raise ValueError('Cell orientation/slice memory exceeds its original image grid')
        if navigation.slab_settings(i).mode != SlabMode.OFF and (dataset.mpr_geometry is None or isinstance(dataset, GridReference)):
            raise ValueError('Saved slab requires a regular intensity volume')
        pet = navigation.pet_display(i)
        if (is_pet_modality(dataset.modality) or fusion) != (pet is not None):
            raise ValueError('Saved PET display does not match source semantics')
    point = navigation.crosshair()
    if point is not None:
        dataset = imaging.load_reference(point.dataset_id)
        if nearest_slice(dataset, 'axial', point.patient_point) is None:
            raise ValueError('Saved crosshair needs valid physical image geometry')


def restore_source(record, paths, native, file_cache, *, cancel=None):
    descriptor = record.descriptor
    if isinstance(descriptor, DicomSeriesDescriptor):
        if len(record.file_keys) != len(descriptor.instances) or not record.file_keys:
            raise ValueError('Incomplete DICOM source selection')
        instances = tuple(replace(item, path=paths[key]) for item, key in zip(descriptor.instances, record.file_keys))
        descriptor = replace(descriptor, instances=instances, source_root=str(Path(instances[0].path).parent))
        discovered = discover_dicom_paths([Path(item.path) for item in instances], descriptor.source_root).series
        if len(discovered) != 1:
            raise ValueError('Saved DICOM selection no longer identifies one image series')
        actual = discovered[0]
        if any(getattr(actual, key) != getattr(descriptor, key) for key in
               ('study_uid', 'series_uid', 'modality', 'description', 'series_number', 'instances')):
            raise ValueError('Saved DICOM metadata does not match the original objects')
        if record.fingerprint is None:
            # Preserve the catalog's original lazy state; no pixel cache was
            # present when saved. All referenced source bytes were verified.
            return descriptor, None
        dataset = load_dicom_series(descriptor, cancel=cancel)
    elif descriptor.kind == ImageKind.SEGMENTATION:
        if record.file_keys or descriptor.dataset_id not in native:
            raise ValueError('Independent segmentation canvas has no embedded mask')
        mask = native[descriptor.dataset_id]
        original = replace(descriptor, dataset_id=mask.segmentation_id.removeprefix('seg:'), kind=ImageKind.SCALAR)
        frames, geometry = file_geometry(FileVolume(original, mask.values, mask.affine))
        if geometry is None:
            raise ValueError('Independent mask requires a regular original grid')
        dataset = GridReference(descriptor.dataset_id, descriptor.description, mask.values.shape, frames, geometry)
    else:
        if len(record.file_keys) != 1 or record.fingerprint is None:
            raise ValueError('File image requires one source and its original value identity')
        source = paths[record.file_keys[0]]
        if source not in file_cache:
            file_cache[source] = load_file(source, cancel=cancel)
        volume = next((v for v in file_cache[source] if v.descriptor.component == descriptor.component), None)
        if volume is None or volume.descriptor.kind != descriptor.kind or volume.descriptor.source_format != descriptor.source_format:
            raise ValueError('Original image component/type is unavailable')
        descriptor = replace(descriptor, source_path=source)
        if descriptor.export_metadata_digest and volume.descriptor.export_metadata_digest != descriptor.export_metadata_digest:
            raise ValueError('Restore the matching PiriView case manifest beside its images folder')
        if (descriptor.export_metadata_digest and not descriptor.ct_modality_reviewed
                and descriptor.modality != volume.descriptor.modality):
            raise ValueError('Saved modality conflicts with the original PiriView export')
        if descriptor.ct_modality_reviewed and not volume.can_review_ct:
            raise ValueError('Reviewed CT classification conflicts with native export identity')
        dataset = image_dataset(replace(volume, descriptor=descriptor,
            export_metadata=volume.export_metadata if descriptor.export_metadata_digest else None))
    if dataset.slice_count != descriptor.image_count:
        raise ValueError('Original image count changed')
    if record.fingerprint is not None and dataset_fingerprint(dataset) != record.fingerprint:
        raise ValueError('Decoded image values or geometry differ from the saved source. Check companion files and decoder versions.')
    if record.calibration is not None:
        from piriview.imaging.calibration import QuantitativeCalibration
        from piriview.core.quantities import ValueSemantics
        if not isinstance(dataset, LoadedImageDataset):
            raise ValueError('Calibration requires a scalar source')
        dataset.quantitative_calibration = QuantitativeCalibration.from_record(record.calibration) if record.calibration else None
        dataset.value_semantics = (dataset.quantitative_calibration.semantics if dataset.quantitative_calibration
                                   else dataset.value_semantics if dataset.masked_metadata else
                                   dataset.source_value_semantics or ValueSemantics())
    return descriptor, dataset


def prepare_workspace(document, resolver):
    if resolver.sources != document.sources:
        raise ValueError('Source resolution belongs to another project')
    if resolver.resolve():
        raise ValueError('Locate all missing or changed original image files before loading')
    source_keys = {s.key for s in document.sources}
    used, descriptors, datasets, file_cache = set(), [], [], {}
    native = {m.native_view_id: m for m in document.masks}
    for record in document.series:
        descriptor = record.descriptor
        if not set(record.file_keys) <= source_keys:
            raise ValueError('Unknown source file reference')
        used.update(record.file_keys)
        if isinstance(descriptor, FusionSeriesDescriptor):
            if record.file_keys or record.fingerprint is not None:
                raise ValueError('A fusion recipe cannot own source pixels')
            descriptors.append(descriptor)
            continue
        descriptor, dataset = restore_source(record, resolver.paths, native, file_cache, cancel=resolver.cancel)
        descriptors.append(descriptor)
        if dataset is not None:
            datasets.append(dataset)
    if used != source_keys:
        raise ValueError('Workspace contains unused source references')
    imaging = ImagingService.from_workspace(ImagingWorkspace(tuple(descriptors), tuple(datasets), document.links))
    # Reopening uses persisted masks/evidence; no model installation is consulted.
    checked_sources = {}
    for mask in document.masks:
        provenance = mask.prediction_provenance
        if provenance is None:
            continue
        if provenance.source_id not in checked_sources:
            from piriview.ai.execution.geometry import content_digest, geometry_digest
            import numpy as np
            snapshot = imaging.acquire_quantitative_snapshot(provenance.source_id, imaging.catalog_revision)
            checked_sources[provenance.source_id] = (
                content_digest(snapshot.values), geometry_digest(snapshot.values.shape, np.asarray(snapshot.affine).reshape(4, 4)),
                tuple(snapshot.values.shape), tuple(snapshot.affine))
        if checked_sources[provenance.source_id] != (provenance.source_content_sha256, provenance.source_geometry_sha256,
                                                      provenance.source_shape, provenance.source_affine):
            raise ValueError('Prediction provenance does not match the restored original source')
    segmentation = SegmentationService()
    segmentation.commit(document.masks, replace_workspace=True)
    segmentation.select(document.segment_selection)
    navigation, presentation, workspace_state = prepare_navigation(
        imaging, segmentation, document.navigation, document.ui_state, document.workspace_state)
    measurements = MeasurementService()
    measurements.restore(document.measurements)
    validate_measurement_sources(imaging, measurements.records())
    vascular = VascularService()
    vascular.restore(document.vascular_annotations)
    from piriview.vascular.measurements import sanitize_associations
    sanitize_associations(vascular, measurements)
    validate_sources(vascular.annotations, imaging)
    three_d = ThreeDService.restored(document.three_d_scene, imaging, segmentation)
    analysis_freshness = verify_archive(document.analyses, OwnerInputs(imaging, segmentation, measurements))
    # Reject a source replaced during decoding as well as one missing at the start.
    if resolver.resolve():
        raise ValueError('An original image changed during project loading')
    return PreparedWorkspace(imaging, segmentation, navigation, presentation, measurements, three_d,
                             document.project_provenance, document.analyses, analysis_freshness, vascular, workspace_state)


def workspace_stamp(imaging, segmentation, navigation, measurements, three_d, vascular=None):
    return (imaging.catalog_revision, imaging.alignment_revision, segmentation.revision,
            measurements.revision, measurements.draft, three_d.revision,
            navigation.presentation_id, navigation.presentation_snapshots(),
            *((vascular.change_token,) if vascular is not None else ()))


def commit_workspace(prepared, imaging, segmentation, navigation, expected_stamp, measurements, three_d, vascular=None):
    if workspace_stamp(imaging, segmentation, navigation, measurements, three_d, vascular) != expected_stamp:
        raise ValueError('Workspace changed while loading. Open the project again.')
    _validate_workspace(prepared.imaging, prepared.segmentation, prepared.navigation, prepared.presentation)
    if prepared.workspace_state is not None:
        checked, _, _ = prepare_workspace_views(prepared.imaging, prepared.segmentation,
            prepared.navigation, prepared.presentation, prepared.workspace_state, _validate_workspace, strict=True)
        if (prepared.navigation.presentation_id != WORKSPACE_DOMAINS[prepared.workspace_state.active_workspace]
                or prepared.navigation.presentation_snapshots() != checked.presentation_snapshots()):
            raise ValueError('Prepared workspace presentations changed while loading')
    validate_measurement_sources(prepared.imaging, prepared.measurements.records())
    if prepared.vascular is not None:
        validate_sources(prepared.vascular.annotations, prepared.imaging)
    # Imaging confirms data-bearing worker shutdown before any live owner changes.
    imaging.adopt_workspace(prepared.imaging)
    navigation.adopt_workspace(prepared.navigation)
    segmentation.adopt_workspace(prepared.segmentation)
    measurements.adopt_workspace(prepared.measurements)
    three_d.adopt(prepared.three_d)
    if vascular is not None:
        vascular.restore(prepared.vascular.annotations if prepared.vascular is not None else None,
                         saved=prepared.vascular.saved if prepared.vascular is not None else None)
