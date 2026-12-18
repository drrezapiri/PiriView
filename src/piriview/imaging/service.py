from __future__ import annotations

from pathlib import Path
from collections import OrderedDict
from typing import Optional
from uuid import uuid4
import numpy as np

from piriview.core.display import PetDisplay
from piriview.core.oblique import ObliqueStack
from piriview.imaging import oblique as oblique_sampling
from piriview.core.fusion import FusionDisplay
from piriview.core.slab import SlabMode
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.fusion.sampling import sample_plane
from piriview.imaging.transforms import RigidTransform
from piriview.imaging.coordinate_mapping import image_coordinate_mapping
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference
from piriview.imaging.workspace import ImagingWorkspace

from piriview.core.slab import SlabSettings
from piriview.imaging.slab import SlabProjection, project_slab

from piriview.imaging.dicom_loader import discover_dicom_series, load_dicom_series
from piriview.imaging.diagnostics import SeriesDiagnostics, describe_series
from piriview.imaging.mpr import ImagePlane, ORIENTATIONS, extract_plane, plane_count
from piriview.imaging import spatial
from piriview.imaging.geometry import Vector3
from piriview.imaging.pet import scalar_value_units, is_pet_modality
from piriview.imaging.relationships import CoordinateBasis, CoordinateLink, CoordinateLinkStatus, coordinate_basis
from piriview.imaging.synchronization import SliceMatch, SliceMatchReason, match_parallel_slice
from piriview.imaging.models import (
    DicomDiscoveryResult,
    DicomSeriesDescriptor,
    LoadedImageDataset,
)


def _supports_spatial_pair(source: LoadedImageDataset, target: LoadedImageDataset) -> bool:
    return (
        is_pet_modality(source.modality) and target.modality.strip().upper() == "CT"
        or is_pet_modality(target.modality) and source.modality.strip().upper() == "CT"
    )


def _supports_fusion_pair(source, target) -> bool:
    """Fusion eligibility is independent of the PET/CT linked-navigation policy."""
    return (isinstance(source, LoadedImageDataset) and isinstance(target, LoadedImageDataset)
            and "CT" in (source.modality.strip().upper(), target.modality.strip().upper()))


class ImagingService:
    """Authoritative owner of the dataset catalog and loaded pixel volumes."""

    def __init__(self):
        self._series_by_id: dict[str, DicomSeriesDescriptor | FusionSeriesDescriptor | FileSeriesDescriptor] = {}
        self._ordered_ids: list[str] = []
        self._loaded_by_id: dict[str, LoadedImageDataset | GridReference] = {}
        self._coordinate_links: dict[frozenset[str], CoordinateLink] = {}
        self._catalog_revision = 0
        self._catalog_barriers = []
        self._slab_cache: OrderedDict[tuple, SlabProjection] = OrderedDict()
        self._fusion_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._alignment_revision = 0

    def add_catalog_barrier(self, callback):
        """Register an owner-thread pre-mutation barrier; exceptions veto publication."""
        if callback not in self._catalog_barriers:
            self._catalog_barriers.append(callback)

    def remove_catalog_barrier(self, callback):
        if callback in self._catalog_barriers:
            self._catalog_barriers.remove(callback)

    def prepare_catalog_change(self):
        for callback in tuple(self._catalog_barriers):
            try:
                callback()
            except Exception as error:
                # Preserve the imaging validation API used by all callers, including
                # fusion creation; no UI needs to know an AI-specific exception type.
                raise ValueError("Workspace change blocked: " + str(error)) from error

    @property
    def catalog_revision(self) -> int:
        return self._catalog_revision

    def discover_dicom_folder(
        self,
        folder: str | Path,
        *,
        recursive: bool = True,
    ) -> DicomDiscoveryResult:
        result = discover_dicom_series(folder, recursive=recursive)
        self.prepare_catalog_change()
        self._series_by_id = {item.dataset_id: item for item in result.series}
        self._ordered_ids = [item.dataset_id for item in result.series]
        self._loaded_by_id.clear()
        self._slab_cache.clear()
        self._fusion_cache.clear()
        self._coordinate_links.clear()
        self._catalog_revision += 1
        return result

    def series(self) -> tuple[DicomSeriesDescriptor | FusionSeriesDescriptor | FileSeriesDescriptor, ...]:
        return tuple(self._series_by_id[item_id] for item_id in self._ordered_ids)

    def workspace_snapshot(self) -> ImagingWorkspace:
        return ImagingWorkspace(self.series(), tuple(self._loaded_by_id.values()), tuple(self._coordinate_links.values()))

    @classmethod
    def from_workspace(cls, workspace: ImagingWorkspace):
        staged = cls()
        ids = [item.dataset_id for item in workspace.descriptors]
        if len(set(ids)) != len(ids) or any(not isinstance(v, str) or not v for v in ids):
            raise ValueError("Project catalog identities must be unique")
        loaded = {item.dataset_id: item for item in workspace.datasets}
        if len(loaded) != len(workspace.datasets) or not set(loaded) <= set(ids):
            raise ValueError("Invalid project source data")
        staged._series_by_id = dict(zip(ids, workspace.descriptors))
        staged._ordered_ids = ids
        staged._loaded_by_id = loaded
        for descriptor in workspace.descriptors:
            if isinstance(descriptor, FileSeriesDescriptor) and descriptor.dataset_id not in loaded:
                raise ValueError("Project source was not fully decoded")
        for link in workspace.links:
            key = frozenset((link.first_dataset_id, link.second_dataset_id))
            if key in staged._coordinate_links:
                raise ValueError("Duplicate project alignment")
            sources = [loaded.get(identity) for identity in (link.first_dataset_id, link.second_dataset_id)]
            if (any(s is None or s.mpr_geometry is None for s in sources)
                    or not _supports_fusion_pair(*sources)
                    or not link.applies_to(link.first_dataset_id, link.second_dataset_id,
                                          sources[0].mpr_geometry.frame_of_reference_uid,
                                          sources[1].mpr_geometry.frame_of_reference_uid)):
                raise ValueError("Saved alignment does not match its original source frames")
            staged._coordinate_links[key] = link
        for descriptor in workspace.descriptors:
            if isinstance(descriptor, FusionSeriesDescriptor):
                base, overlay = staged.validate_fusion_pair(descriptor.base_dataset_id, descriptor.overlay_dataset_id)
                if descriptor.image_count != base.slice_count or staged.coordinate_transform(overlay.dataset_id, base.dataset_id) is None:
                    raise ValueError("Fusion reference or alignment is missing")
        return staged

    def adopt_workspace(self, staged, *, before_adopt=None) -> None:
        """Publish already validated data, retaining service identity/subscriptions."""
        self.prepare_catalog_change()
        series, order = dict(staged._series_by_id), list(staged._ordered_ids)
        loaded, links = dict(staged._loaded_by_id), dict(staged._coordinate_links)
        # Prepared additive peers commit after barriers/all allocations and before
        # these non-callback owner swaps. A rejected peer leaves imaging untouched.
        if before_adopt is not None:
            before_adopt()
        self._series_by_id, self._ordered_ids = series, order
        self._loaded_by_id, self._coordinate_links = loaded, links
        self._catalog_revision += 1
        self._alignment_revision += 1
        self._slab_cache.clear()
        self._fusion_cache.clear()

    def series_by_id(self, dataset_id: str) -> Optional[DicomSeriesDescriptor | FusionSeriesDescriptor | FileSeriesDescriptor]:
        return self._series_by_id.get(str(dataset_id))

    def series_index_by_id(self, dataset_id: str) -> Optional[int]:
        try:
            return self._ordered_ids.index(str(dataset_id))
        except ValueError:
            return None

    def load_series(self, dataset_id: str) -> LoadedImageDataset | GridReference:
        dataset_id = str(dataset_id)
        cached = self._loaded_by_id.get(dataset_id)
        if cached is not None:
            return cached

        descriptor = self.series_by_id(dataset_id)
        if descriptor is None:
            raise KeyError(f"Unknown dataset id: {dataset_id}")

        if isinstance(descriptor, FusionSeriesDescriptor):
            raise ValueError("Fusion has separate source volumes; use its reference/layer APIs")
        loaded = load_dicom_series(descriptor)
        self._loaded_by_id[dataset_id] = loaded
        return loaded

    def loaded_dataset(self, dataset_id: str) -> Optional[LoadedImageDataset | GridReference]:
        return self._loaded_by_id.get(str(dataset_id))

    def acquire_quantitative_snapshot(self, dataset_id, expected_revision):
        """Pin an already decoded original scalar volume on the owner thread.

        This API never decodes or copies a volume. Unloaded sources must first use
        the application's import/load preparation flow; fusion/RGB are not scalars.
        """
        from piriview.core.snapshots import QuantitativeSnapshot
        if expected_revision != self.catalog_revision:
            raise ValueError("stale_catalog")
        item = self.loaded_dataset(dataset_id)
        if item is None:
            raise ValueError("source_not_loaded")
        if not isinstance(item, LoadedImageDataset):
            raise ValueError("source_not_scalar")
        geometry = item.mpr_geometry
        if geometry is None:
            raise ValueError("source_geometry_unavailable")
        affine = np.eye(4)
        affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
        affine[:3, 3] = geometry.origin
        return QuantitativeSnapshot(item.dataset_id, self.catalog_revision, item.volume,
                                    tuple(float(v) for v in affine.flat), item.dataset_id,
                                    item.description, semantics=item.value_semantics,
                                    dicom_hu_conflict=item.dicom_hu_conflict)

    def set_quantitative_calibration(self, dataset_id, calibration):
        from .calibration import QuantitativeCalibration
        from piriview.core.quantities import ValueSemantics
        item = self.loaded_dataset(dataset_id)
        if not isinstance(item, LoadedImageDataset):
            raise ValueError("Select a loaded scalar image")
        if calibration is not None and type(calibration) is not QuantitativeCalibration:
            raise ValueError("Invalid calibration")
        if calibration is not None and item.value_semantics.legacy_unvalidated:
            raise ValueError("Unvalidated legacy values cannot be assigned validated HU or concentration units")
        if item.quantitative_calibration == calibration:
            return
        self.prepare_catalog_change()
        from copy import copy
        item = copy(item)
        item.quantitative_calibration = calibration
        item.value_semantics = calibration.semantics if calibration else item.source_value_semantics or ValueSemantics()
        self._loaded_by_id[dataset_id] = item
        self._catalog_revision += 1

    def series_diagnostics(self, dataset_id: str) -> SeriesDiagnostics:
        descriptor = self.series_by_id(dataset_id)
        if descriptor is None:
            raise KeyError(dataset_id)
        if isinstance(descriptor, FileSeriesDescriptor):
            loaded = self.loaded_dataset(dataset_id)
            return SeriesDiagnostics(dataset_id, (
                ("Type", descriptor.kind.value), ("Format", descriptor.source_format),
                ("Description", descriptor.description), ("Component indices (zero-based)", str(descriptor.component)),
                ("Shape (slice, row, column)", str(loaded.shape) if loaded is not None else "Not loaded"),
                ("Physical geometry", str(loaded.mpr_geometry) if loaded is not None else "Not loaded"),
                ("Notes", "; ".join(descriptor.notes)),
                ("Modality", descriptor.modality + (" (confirmed during NIfTI import)" if descriptor.ct_modality_reviewed
                    else " (verified PiriView export metadata)" if descriptor.export_metadata_digest else "")),
                ("Value meaning", scalar_value_units(loaded) if isinstance(loaded, LoadedImageDataset) else "Source values"),
            ))
        if isinstance(descriptor, FusionSeriesDescriptor):
            mapping = self.coordinate_transform(descriptor.overlay_dataset_id, descriptor.base_dataset_id)
            return SeriesDiagnostics(dataset_id, (
                ("Type", "Virtual fusion; separate source values; CT reference grid"),
                ("Description", descriptor.description),
                ("CT source", descriptor.base_dataset_id),
                ("Overlay source", descriptor.overlay_dataset_id),
                ("Overlay to CT rotation", str(mapping.rotation) if mapping else "Unavailable"),
                ("Overlay to CT translation (mm)", str(mapping.translation) if mapping else "Unavailable"),
                ("Alignment scope", "Exact source pair; shared by linked views and fusion entries; session only"),
            ))
        return describe_series(descriptor, self.loaded_dataset(dataset_id))

    def coordinate_link(self, first_id: str, second_id: str) -> CoordinateLink | None:
        return self._coordinate_links.get(frozenset((self.reference_id(first_id), self.reference_id(second_id))))

    def coordinate_link_status(self, first_id: str, second_id: str) -> CoordinateLinkStatus:
        first_id, second_id = self.reference_id(first_id), self.reference_id(second_id)
        first, second = self.loaded_dataset(first_id), self.loaded_dataset(second_id)
        reason = ""
        if first_id == second_id:
            reason = "One series already uses exact-index sync."
        elif first is None or second is None:
            reason = "Load both series in viewports first."
        elif not _supports_spatial_pair(first, second):
            reason = "Coordinate links currently support PET/CT pairs."
        elif first.mpr_geometry is None or second.mpr_geometry is None:
            reason = "Both series need valid regular volume geometry."
        else:
            first_uid = first.mpr_geometry.frame_of_reference_uid.strip()
            second_uid = second.mpr_geometry.frame_of_reference_uid.strip()
            if not first_uid or not second_uid:
                reason = "Both series need a nonempty frame of reference."
            elif first_uid == second_uid:
                reason = "These series already share a frame of reference; no coordinate link is needed."
        relationship = self.coordinate_link(first_id, second_id)
        linked = relationship is not None
        if linked and not relationship.transform.is_identity:
            return CoordinateLinkStatus(True, False, "User-defined rigid alignment. Edit this pair in the Fusion window.")
        return CoordinateLinkStatus(linked, not reason, reason or (
            "User-linked coordinates (alignment assumed)." if linked else
            "Frame IDs differ. Link only a known aligned pair that already shares patient coordinates."
        ))

    def set_coordinate_link(self, first_id: str, second_id: str, enabled: bool) -> bool:
        """Create/remove one explicit identity relationship; never align images."""
        first_id, second_id = self.reference_id(first_id), self.reference_id(second_id)
        key = frozenset((first_id, second_id))
        if not enabled:
            if any(isinstance(d, FusionSeriesDescriptor) and frozenset((d.base_dataset_id, d.overlay_dataset_id)) == key for d in self.series()):
                raise ValueError("This pair is used by a fused series. Edit its alignment in the Fusion window.")
            removed = self._coordinate_links.pop(key, None) is not None
            if removed:
                self._alignment_revision += 1
                self._fusion_cache.clear()
            return removed
        status = self.coordinate_link_status(first_id, second_id)
        if not status.available:
            raise ValueError(status.description)
        if status.linked:
            return False
        first = self.loaded_dataset(first_id).mpr_geometry
        second = self.loaded_dataset(second_id).mpr_geometry
        self._coordinate_links[key] = CoordinateLink(
            first_id, second_id, first.frame_of_reference_uid.strip(), second.frame_of_reference_uid.strip(),
        )
        self._alignment_revision += 1
        self._fusion_cache.clear()
        return True

    def available_orientations(self, dataset_id: str) -> tuple[str, ...]:
        loaded = self.load_reference(dataset_id)
        return ORIENTATIONS if loaded.mpr_geometry is not None else ("axial",)

    def mpr_unavailable_reason(self, dataset_id: str) -> str:
        return self.load_reference(dataset_id).mpr_unavailable_reason

    def plane_count(self, dataset_id: str, orientation: str, oblique: ObliqueStack | None = None) -> int:
        if orientation == "oblique":
            oblique_sampling.require_volume(self.load_reference(dataset_id))
            if oblique is None:
                raise ValueError("Missing oblique plane definition")
            return oblique.count
        return plane_count(self.load_reference(dataset_id), orientation)

    def plane(self, dataset_id: str, orientation: str, slice_index: int, oblique: ObliqueStack | None = None) -> ImagePlane:
        if orientation == "oblique":
            return self.slab_plane(dataset_id, orientation, slice_index, SlabSettings(), oblique).plane
        return extract_plane(self.load_reference(dataset_id), orientation, slice_index)

    def patient_from_pixel(self, dataset_id: str, orientation: str, slice_index: int,
                           row: float, column: float, oblique: ObliqueStack | None = None) -> Vector3 | None:
        if orientation == "oblique":
            if not (-.5 <= row <= oblique.shape[0]-.5 and -.5 <= column <= oblique.shape[1]-.5):
                return None
            point = oblique_sampling.plane_geometry(oblique, slice_index).patient_point(row, column)
            return point if self.nearest_slice(dataset_id, orientation, point, oblique) is not None else None
        return spatial.patient_from_pixel(self.load_reference(dataset_id), orientation, slice_index, row, column)

    def slab_plane(self, dataset_id: str, orientation: str, slice_index: int,
                   settings: SlabSettings, oblique: ObliqueStack | None = None) -> SlabProjection:
        """Bounded derived-image cache; navigation and source volumes are unchanged."""
        key = (dataset_id, orientation, slice_index, settings, oblique)
        result = self._slab_cache.get(key)
        if result is None:
            dataset = self.load_reference(dataset_id)
            result = (oblique_sampling.project(dataset, oblique, slice_index, settings) if orientation == "oblique"
                      else project_slab(dataset, orientation, slice_index, settings))
            self._slab_cache[key] = result
        self._slab_cache.move_to_end(key)
        while len(self._slab_cache) > 8:
            self._slab_cache.popitem(last=False)
        return result

    def nearest_slice(self, dataset_id: str, orientation: str, point: Vector3, oblique: ObliqueStack | None = None) -> int | None:
        if orientation == "oblique":
            return oblique_sampling.nearest_index(self.load_reference(dataset_id), oblique, point)
        return spatial.nearest_slice(self.load_reference(dataset_id), orientation, point)

    def spatial_pair_basis(self, source_id: str, target_id: str, *, allow_committed_fusion=True) -> CoordinateBasis | None:
        """Read-only coordinate eligibility, independent of displayed orientation.

        Point/plane tools reuse the scrolling relationship and pair policy, but
        can operate across intersecting planes. No new volume is loaded here.
        Linked Oblique rotation explicitly retains its pre-existing pair policy.
        """
        source_id, target_id = self.reference_id(source_id), self.reference_id(target_id)
        source, target = self.loaded_dataset(source_id), self.loaded_dataset(target_id)
        if (source is None or target is None or source.mpr_geometry is None
                or target.mpr_geometry is None):
            return None
        if source_id == target_id:
            return CoordinateBasis.SAME_DATASET
        if not (_supports_spatial_pair(source, target) or
                (allow_committed_fusion and self.approved_fusion_pair(source_id, target_id))):
            return None
        return coordinate_basis(source.mpr_geometry.frame_of_reference_uid, target.mpr_geometry.frame_of_reference_uid,
                                 source_dataset_id=source_id, target_dataset_id=target_id,
                                 coordinate_link=self.coordinate_link(source_id, target_id))

    def approved_fusion_pair(self, first_id: str, second_id: str) -> bool:
        """Exact numerical endpoints of a committed Fusion, never inferred pairs."""
        first_id,second_id=self.reference_id(first_id),self.reference_id(second_id)
        if first_id==second_id:return False
        endpoints={first_id,second_id}
        if not any(isinstance(d,FusionSeriesDescriptor) and
                   {d.base_dataset_id,d.overlay_dataset_id}==endpoints for d in self._series_by_id.values()):
            return False
        first,second=self.loaded_dataset(first_id),self.loaded_dataset(second_id)
        return (_supports_fusion_pair(first,second) and first.mpr_geometry is not None
                and second.mpr_geometry is not None
                and self.image_coordinate_mapping(first_id,second_id).transform is not None)

    def scroll_pair_basis(self, source_id: str, target_id: str):
        basis=self.spatial_pair_basis(source_id,target_id)
        if basis is not None:return basis
        if not self.approved_fusion_pair(source_id,target_id):return None
        source_id,target_id=self.reference_id(source_id),self.reference_id(target_id)
        source,target=self.loaded_dataset(source_id),self.loaded_dataset(target_id)
        return coordinate_basis(source.mpr_geometry.frame_of_reference_uid,target.mpr_geometry.frame_of_reference_uid,
            source_dataset_id=source_id,target_dataset_id=target_id,coordinate_link=self.coordinate_link(source_id,target_id))

    def linked_nearest_slice(self, source_id: str, target_id: str, orientation: str,
                             point: Vector3, oblique: ObliqueStack | None = None) -> int | None:
        if self.spatial_pair_basis(source_id, target_id) is None:
            return None
        return self.nearest_slice(target_id, orientation, self.coordinate_transform(source_id, target_id).point(point), oblique)

    def linked_crosshair_pixel(self, source_id: str, target_id: str, orientation: str,
                               slice_index: int, point: Vector3, oblique: ObliqueStack | None = None) -> spatial.PixelPoint | None:
        if self.spatial_pair_basis(source_id, target_id) is None:
            return None
        mapped = self.coordinate_transform(source_id, target_id).point(point)
        if orientation == "oblique":
            if self.nearest_slice(target_id, orientation, mapped, oblique) != slice_index:
                return None
            row, column, _ = oblique_sampling.plane_geometry(oblique, slice_index).pixel_coordinates(mapped)
            return (row, column)
        return spatial.crosshair_pixel(self.reference_dataset(target_id), orientation, slice_index, mapped)

    def cross_series_slice_match(
        self, source_id: str, source_orientation: str, source_index: int,
        target_id: str, target_orientation: str,
        source_oblique: ObliqueStack | None = None, target_oblique: ObliqueStack | None = None,
    ) -> SliceMatch:
        """Bounded PET/CT and exact approved Fusion-pair slice matching.

        StudyInstanceUID groups an exam; it is not the spatial reference. Paired
        exports may have different study IDs. The matcher requires a shared frame
        or a user-declared coordinate link for this exact pair. Geometry similarity
        cannot register frames. Both routes retain volume/plane/coverage guards.
        Same-dataset index sync stays in Nav2.
        """
        source_ref,target_ref=self.reference_id(source_id),self.reference_id(target_id)
        fusion_pair=self.approved_fusion_pair(source_ref,target_ref)
        # PET/CT retains its established coverage and linked-navigation policy.
        # Fusion aliases sharing one reference also use finite plane geometry for
        # oblique display stacks; they are never a new cross-dataset permission.
        fusion_alias=(source_ref==target_ref and
            (self.fusion_descriptor(source_id) is not None or self.fusion_descriptor(target_id) is not None))
        pet_pair=fusion_pair and _supports_spatial_pair(self.loaded_dataset(source_ref),self.loaded_dataset(target_ref))
        if (fusion_pair and not pet_pair) or (fusion_alias and "oblique" in (source_orientation,target_orientation)):
            source,target=self.load_reference(source_ref),self.load_reference(target_ref)
            def working_grid(dataset,orientation,stack):
                if orientation!='oblique':return dataset.mpr_geometry,dataset.shape,ORIENTATIONS.index(orientation),None
                if stack is None:return None,dataset.shape,0,None
                from piriview.imaging.geometry import VolumeGeometry
                plane=oblique_sampling.plane_geometry(stack,0,dataset.mpr_geometry.frame_of_reference_uid)
                grid=VolumeGeometry(plane.origin,tuple(np.asarray(stack.normal)*stack.step_mm),
                    plane.row_step,plane.column_step,dataset.mpr_geometry.frame_of_reference_uid)
                return grid,(stack.count,*stack.shape),0,(dataset.mpr_geometry,dataset.shape)
            sg,ss,sa,sc=working_grid(source,source_orientation,source_oblique)
            tg,ts,ta,tc=working_grid(target,target_orientation,target_oblique)
            return match_parallel_slice(sg,ss,sa,source_index,tg,ts,ta,
                coordinate_link=self.coordinate_link(source_ref,target_ref),source_dataset_id=source_ref,
                target_dataset_id=target_ref,plane_overlap=True,source_coverage=sc,target_coverage=tc)
        if "oblique" in (source_orientation, target_orientation):
            basis = self.spatial_pair_basis(source_id, target_id)
            if basis is None:
                return SliceMatch(SliceMatchReason.DIFFERENT_FRAME)
            source = self.plane(source_id, source_orientation, source_index, source_oblique)
            point = source.geometry.patient_point((source.pixels.shape[0]-1)/2, (source.pixels.shape[1]-1)/2)
            mapped = self.coordinate_transform(source_id, target_id).point(point)
            index = self.nearest_slice(target_id, target_orientation, mapped, target_oblique)
            if index is None:
                return SliceMatch(SliceMatchReason.OUTSIDE_COVERAGE)
            target = self.plane(target_id, target_orientation, index, target_oblique)
            return SliceMatch(SliceMatchReason.MATCHED, index, target.geometry.pixel_coordinates(mapped)[2], basis)
        if source_orientation != target_orientation:
            return SliceMatch(SliceMatchReason.DIFFERENT_ORIENTATION)
        source_id, target_id = self.reference_id(source_id), self.reference_id(target_id)
        source = self.load_series(source_id)
        target = self.load_series(target_id)
        if source_id == target_id:
            return SliceMatch(SliceMatchReason.MATCHED, source_index, 0., CoordinateBasis.SAME_DATASET)
        if not _supports_spatial_pair(source, target):
            return SliceMatch(SliceMatchReason.UNSUPPORTED_PAIR)
        axis = ORIENTATIONS.index(source_orientation)
        return match_parallel_slice(
            source.mpr_geometry, source.shape, axis, source_index,
            target.mpr_geometry, target.shape, axis,
            coordinate_link=self.coordinate_link(source_id, target_id),
            source_dataset_id=source_id, target_dataset_id=target_id,
        )

    def crosshair_pixel(self, dataset_id: str, orientation: str, slice_index: int,
                        point: Vector3) -> spatial.PixelPoint | None:
        return spatial.crosshair_pixel(self.load_reference(dataset_id), orientation, slice_index, point)

    def locator_line(self, dataset_id: str, source_orientation: str, source_index: int,
                     target_orientation: str, target_index: int) -> spatial.PixelLine | None:
        self.load_reference(dataset_id)
        return self.linked_locator_line(dataset_id, source_orientation, source_index,
                                         dataset_id, target_orientation, target_index)

    def linked_locator_line(self, source_id: str, source_orientation: str, source_index: int,
                            target_id: str, target_orientation: str, target_index: int,
                            source_oblique: ObliqueStack | None = None, target_oblique: ObliqueStack | None = None) -> spatial.PixelLine | None:
        if self.spatial_pair_basis(source_id, target_id) is None:
            return None
        source = self.plane(source_id, source_orientation, source_index, source_oblique)
        target = self.plane(target_id, target_orientation, target_index, target_oblique)
        return spatial.plane_intersection(self.coordinate_transform(source_id, target_id).plane(source.geometry), target.geometry, target.pixels.shape,
                                           source_shape=source.pixels.shape if source_id != target_id else None)

    @property
    def alignment_revision(self) -> int:
        return self._alignment_revision

    def fusion_descriptor(self, dataset_id: str) -> FusionSeriesDescriptor | None:
        value = self.series_by_id(dataset_id)
        return value if isinstance(value, FusionSeriesDescriptor) else None

    def reference_id(self, dataset_id: str) -> str:
        fusion = self.fusion_descriptor(dataset_id)
        return fusion.base_dataset_id if fusion else dataset_id

    def reference_dataset(self, dataset_id: str) -> LoadedImageDataset | GridReference | None:
        return self.loaded_dataset(self.reference_id(dataset_id))

    def load_reference(self, dataset_id: str) -> LoadedImageDataset | GridReference:
        return self.load_series(self.reference_id(dataset_id))

    def coordinate_transform(self, source_id: str, target_id: str) -> RigidTransform | None:
        """Read the physical pair mapping; navigation checks spatial_pair_basis separately.

        Different frames require an exact, explicitly reviewed relationship. Similar
        grids never supply one. Fusion aliases retain their reference coordinates.
        """
        source_id, target_id = self.reference_id(source_id), self.reference_id(target_id)
        source, target = self.loaded_dataset(source_id), self.loaded_dataset(target_id)
        if source_id != target_id and not _supports_fusion_pair(source, target):
            return None
        return image_coordinate_mapping(source, target, self.coordinate_link(source_id, target_id)).transform

    def image_coordinate_mapping(self, source_id: str, target_id: str):
        """Mask sharing can use any validated shared frame, independent of modality.

        This reads the existing exact-pair alignment; it does not broaden Nav2 sync.
        """
        source_id, target_id = self.reference_id(source_id), self.reference_id(target_id)
        return image_coordinate_mapping(self.loaded_dataset(source_id), self.loaded_dataset(target_id),
                                        self.coordinate_link(source_id, target_id))

    def validate_fusion_pair(self, base_id: str, overlay_id: str):
        if not base_id or not overlay_id or base_id == overlay_id:
            raise ValueError("Choose different CT and scalar overlay sources")
        if self.fusion_descriptor(base_id) or self.fusion_descriptor(overlay_id):
            raise ValueError("Choose original CT and scalar overlay sources")
        base, overlay = self.load_series(base_id), self.load_series(overlay_id)
        if base.modality.strip().upper() != "CT" or not _supports_fusion_pair(base, overlay):
            raise ValueError("Fusion needs a CT base and a scalar image overlay")
        if any(d.mpr_geometry is None or not d.mpr_geometry.frame_of_reference_uid.strip() for d in (base, overlay)):
            raise ValueError("Both sources need regular geometry and nonempty frame IDs")
        return base, overlay

    def set_pair_alignment(self, base_id: str, overlay_id: str, mapping: RigidTransform,
                           *, catalog_revision: int, alignment_revision: int) -> None:
        self._check_fusion_revisions(catalog_revision, alignment_revision)
        link = self._prepare_pair_alignment(base_id, overlay_id, mapping)
        key = frozenset((base_id, overlay_id))
        if self._coordinate_links.get(key) != link:
            if link is None:
                self._coordinate_links.pop(key, None)
            else:
                self._coordinate_links[key] = link
            self._alignment_revision += 1
            self._fusion_cache.clear()

    def _check_fusion_revisions(self, catalog_revision: int, alignment_revision: int):
        if catalog_revision != self.catalog_revision or alignment_revision != self.alignment_revision:
            raise ValueError("Sources or alignment changed. Reopen the Fusion window.")

    def _prepare_pair_alignment(self, base_id: str, overlay_id: str, mapping: RigidTransform):
        """Validate and construct a relationship without publishing any state."""
        base, overlay = self.validate_fusion_pair(base_id, overlay_id)
        if not isinstance(mapping, RigidTransform):
            raise TypeError("Alignment must be a validated rigid transform")
        base_uid = base.mpr_geometry.frame_of_reference_uid.strip()
        overlay_uid = overlay.mpr_geometry.frame_of_reference_uid.strip()
        if mapping.is_identity and base_uid == overlay_uid:
            return None
        current = self.coordinate_link(base_id, overlay_id)
        if (current is not None and current.applies_to(overlay_id, base_id, overlay_uid, base_uid)
                and current.mapping(overlay_id) == mapping):
            return current
        return CoordinateLink(overlay_id, base_id, overlay_uid, base_uid, mapping)

    def commit_fusion(self, base_id: str, overlay_id: str, mapping: RigidTransform, *,
                      catalog_revision: int, alignment_revision: int, description: str,
                      window_center: float, window_width: float, pet_display: PetDisplay,
                      display: FusionDisplay = FusionDisplay(),
                      existing_id: str | None = None) -> FusionSeriesDescriptor:
        """Publish a reviewed alignment and optional new recipe as one owner transaction.

        Descriptor validation and catalog vetoes happen before publication. Recheck
        revisions after callbacks so real external changes are never overwritten or
        rolled back. No draft alignment is exposed even to catalog barriers.
        """
        self._check_fusion_revisions(catalog_revision, alignment_revision)
        link = self._prepare_pair_alignment(base_id, overlay_id, mapping)
        if existing_id is not None:
            descriptor = self.fusion_descriptor(existing_id)
            if descriptor is None or (descriptor.base_dataset_id, descriptor.overlay_dataset_id) != (base_id, overlay_id):
                raise ValueError("Fusion sources changed. Reopen its alignment window.")
        else:
            base = self.loaded_dataset(base_id)
            descriptor = FusionSeriesDescriptor("fusion:" + str(uuid4()), base_id, overlay_id,
                description.strip() or "Fused image", base.slice_count, window_center, window_width,
                pet_display, display)
            self.prepare_catalog_change()
        self._check_fusion_revisions(catalog_revision, alignment_revision)
        # Stage container allocations too; publication below has no callbacks or
        # fallible validation and is synchronous on the imaging owner's thread.
        key = frozenset((base_id, overlay_id))
        alignment_changed = self._coordinate_links.get(key) != link
        links = dict(self._coordinate_links)
        if link is None:
            links.pop(key, None)
        else:
            links[key] = link
        series, ordered = dict(self._series_by_id), list(self._ordered_ids)
        if existing_id is None:
            series[descriptor.dataset_id] = descriptor
            ordered.append(descriptor.dataset_id)
        self._coordinate_links, self._series_by_id, self._ordered_ids = links, series, ordered
        if alignment_changed:
            self._alignment_revision += 1
            self._fusion_cache.clear()
        if existing_id is None:
            self._catalog_revision += 1
        return descriptor

    def add_fusion(self, base_id: str, overlay_id: str, *, description: str,
                   window_center: float, window_width: float, pet_display: PetDisplay,
                   display: FusionDisplay = FusionDisplay()) -> FusionSeriesDescriptor:
        self.validate_fusion_pair(base_id, overlay_id)
        mapping = self.coordinate_transform(overlay_id, base_id)
        if mapping is None:
            raise ValueError("Confirm or adjust the pair alignment before adding fusion")
        return self.commit_fusion(base_id, overlay_id, mapping,
            catalog_revision=self.catalog_revision, alignment_revision=self.alignment_revision,
            description=description, window_center=window_center, window_width=window_width,
            pet_display=pet_display, display=display)

    def fusion_overlay(self, dataset_id: str, orientation: str, index: int,
                       settings: SlabSettings, oblique: ObliqueStack | None = None) -> np.ndarray | None:
        descriptor = self.fusion_descriptor(dataset_id)
        if descriptor is None:
            raise ValueError("Expected a fusion series")
        mapping = self.coordinate_transform(descriptor.overlay_dataset_id, descriptor.base_dataset_id)
        if mapping is None:
            return None
        key = (descriptor.base_dataset_id, descriptor.overlay_dataset_id, mapping, orientation, index, settings, oblique)
        cached = self._fusion_cache.get(key)
        if cached is not None:
            self._fusion_cache.move_to_end(key)
            return cached
        base = self.load_series(descriptor.base_dataset_id)
        overlay = self.load_series(descriptor.overlay_dataset_id)
        if orientation == "oblique":
            result = oblique_sampling.project(base, oblique, index, settings, sampled_dataset=overlay, mapping=mapping).plane.pixels
            self._fusion_cache[key] = result
            while len(self._fusion_cache) > 8:
                self._fusion_cache.popitem(last=False)
            return result
        extent = self.slab_plane(dataset_id, orientation, index, settings).extent
        # Accumulate one plane at a time to bound memory even for thick slabs.
        result = None
        counts = None
        indices = range(extent.first_index, extent.last_index + 1) if extent is not None else (index,)
        for sample_index in indices:
            plane = extract_plane(base, orientation, sample_index)
            values = sample_plane(overlay.volume, overlay.mpr_geometry, plane.geometry, plane.pixels.shape, mapping)
            if settings.mode == SlabMode.AVERAGE:
                finite = np.isfinite(values)
                if result is None:
                    result, counts = np.zeros(values.shape, dtype=float), np.zeros(values.shape, dtype=np.int32)
                result += np.where(finite, values, 0)
                counts += finite
            elif result is None:
                result = values.copy()
            else:
                result = (np.fmin if settings.mode == SlabMode.MINIP else np.fmax)(result, values)
        if counts is not None:
            result = np.divide(result, counts, out=np.full(result.shape, np.nan), where=counts > 0)
        result = np.asarray(result, dtype=np.float32)
        result.flags.writeable = False
        self._fusion_cache[key] = result
        while len(self._fusion_cache) > 8:
            self._fusion_cache.popitem(last=False)
        return result

    def commit_import(self, descriptors, datasets, *, replace_workspace: bool, expected_revision: int) -> None:
        """Publish staged source data; all validation precedes catalog mutation."""
        if expected_revision != self._catalog_revision:
            raise ValueError("Workspace changed; review the import again")
        catalog = {} if replace_workspace else dict(self._series_by_id)
        ordered = [] if replace_workspace else list(self._ordered_ids)
        loaded = {} if replace_workspace else dict(self._loaded_by_id)
        for descriptor in descriptors:
            if descriptor.dataset_id not in catalog:
                ordered.append(descriptor.dataset_id)
            catalog[descriptor.dataset_id] = descriptor
        for dataset in datasets:
            if dataset.dataset_id not in catalog:
                raise ValueError("Imported pixels have no catalog entry")
            loaded[dataset.dataset_id] = dataset
        if any(item.dataset_id not in loaded for item in descriptors):
            raise ValueError("Every new series must be decoded before import commit")
        if not catalog:
            raise ValueError("An empty import cannot replace the workspace")
        self.prepare_catalog_change()
        self._series_by_id, self._ordered_ids, self._loaded_by_id = catalog, ordered, loaded
        if replace_workspace:
            self._coordinate_links.clear()
            self._alignment_revision += 1
        self._slab_cache.clear()
        self._fusion_cache.clear()
        self._catalog_revision += 1

    def stage_series_removal(self, removed):
        return ([s for s in self._ordered_ids if s not in removed],
                {k: v for k,v in self._series_by_id.items() if k not in removed},
                {k: v for k,v in self._loaded_by_id.items() if k not in removed},
                {k: v for k,v in self._coordinate_links.items() if k.isdisjoint(removed)})

    def publish_series_removal(self, staged):
        self._ordered_ids, self._series_by_id, self._loaded_by_id, self._coordinate_links = staged
        self._fusion_cache.clear()
        self._slab_cache.clear()
        self._catalog_revision += 1
        self._alignment_revision += 1

    def clear(self) -> None:
        self.prepare_catalog_change()
        self._series_by_id.clear()
        self._ordered_ids.clear()
        self._loaded_by_id.clear()
        self._slab_cache.clear()
        self._fusion_cache.clear()
        self._coordinate_links.clear()
        self._catalog_revision += 1
