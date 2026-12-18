"""Format adapters. Source values and physical coordinates are never conflated.

NiBabel exposes RAS+ affines; the viewer uses DICOM LPS millimetres. SimpleITK
already exposes LPS. Extra scalar dimensions become separate catalog components.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
import shlex

import numpy as np

from piriview.imaging.file_models import FileSeriesDescriptor, GridReference, ImageKind
from piriview.imaging.geometry import FrameGeometry, validate_volume_geometry, VolumeGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.nifti_export_metadata import ExportMetadata, read_export_metadata
from piriview.imaging.segmentation_geometry import SourceGeometryEvidence

VOLUME_SUFFIXES = (".nii", ".nii.gz", ".hdr", ".hdr.gz", ".img", ".img.gz",
                   ".nrrd", ".nhdr", ".mha", ".mhd", ".mgh", ".mgz")
RASTER_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp")
OPEN_FILTER = ("Supported images (*.dcm *.dicom *.ima *.nii *.nii.gz *.hdr *.hdr.gz *.img *.img.gz "
               "*.nrrd *.nhdr *.mha *.mhd *.mgh *.mgz *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp);;"
               "Medical volumes (*.nii *.nii.gz *.hdr *.img *.nrrd *.nhdr *.mha *.mhd *.mgh *.mgz);;"
               "DICOM (*.dcm *.dicom *.ima);;All files (*)")


@dataclass(frozen=True)
class FileVolume:
    descriptor: FileSeriesDescriptor
    pixels: np.ndarray
    affine: np.ndarray | None  # (column, row, slice, 1) -> LPS mm
    assumptions: tuple[str, ...] = ()
    label_info: tuple[tuple[int, str, tuple[int, int, int] | None, bool, bool], ...] = ()
    geometry_evidence: SourceGeometryEvidence | None = None
    masked_metadata: dict | None = None
    export_metadata: ExportMetadata | None = None

    @property
    def shape(self):
        return self.pixels.shape[:3]

    @property
    def can_review_ct(self):
        if (self.descriptor.source_format != "nifti" or self.descriptor.kind != ImageKind.SCALAR
                or self.descriptor.modality != "IMAGE" or self.masked_metadata is not None):
            return False
        metadata = self.export_metadata
        return metadata is None or (metadata.calibration is None and not metadata.hu_conflict
            and not metadata.pet_units.code and (metadata.semantics is None
            or metadata.semantics.quantity == "unknown" and metadata.semantics.unit_code == "source_value"))

    @property
    def can_segment(self):
        return self.descriptor.kind == ImageKind.SCALAR and self.affine is not None


def _identity(path, component, pixels, affine):
    stat = path.stat()
    digest = sha256(f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{component}|{pixels.shape}|{pixels.dtype}".encode())
    # Include decoded content: detached raw/image companions can change without
    # their header's timestamp changing. Never reuse a live grid in that case.
    digest.update(memoryview(pixels).cast("B"))
    if affine is not None:
        digest.update(affine.tobytes())
    return "file:" + digest.hexdigest()[:32]


def _check_affine(affine):
    affine = np.asarray(affine, dtype=float)
    if (affine.shape != (4, 4) or not np.isfinite(affine).all()
            or not np.allclose(affine[3], (0, 0, 0, 1))
            or abs(np.linalg.det(affine[:3, :3])) < 1e-12):
        raise ValueError("Missing, nonfinite or singular spatial affine")
    return affine


def _volume(path, pixels, affine, fmt, component=(), assumptions=(), notes=(), color=False, label_info=(),
            geometry_evidence=None):
    pixels = np.asarray(pixels)
    if pixels.dtype.kind not in "buif" or any(size < 1 for size in pixels.shape):
        raise ValueError("Only real scalar or RGB image values are supported")
    if pixels.ndim != (4 if color else 3):
        raise ValueError("Expected a spatial volume, with color channels kept separate")
    if affine is not None:
        affine = _check_affine(affine).copy()
        # Keep the donor's column/row/slice convention, ordering slices along
        # their normal. Flip the array and affine together, without resampling.
        if np.dot(np.cross(affine[:3, 0], affine[:3, 1]), affine[:3, 2]) < 0:
            affine[:3, 3] += affine[:3, 2] * (pixels.shape[0] - 1)
            affine[:3, 2] *= -1
            pixels = pixels[::-1]
            if geometry_evidence is not None:
                geometry_evidence = replace(geometry_evidence,
                    loader_flips=(*geometry_evidence.loader_flips, "Z"))
        lengths = np.linalg.norm(affine[:3, :3], axis=0)
        directions = affine[:3, :3] / lengths
        if not np.allclose(directions.T @ directions, np.eye(3), atol=1e-4):
            notes = (*notes, "Sheared grid: source planes only; affine retained for mask sampling.")
    name = path.name + (" · component " + ",".join(str(i + 1) for i in component) if component else "")
    # Discovery and committed image owners share the same immutable native values.
    from piriview.core.snapshots import immutable_array
    pixels = immutable_array(pixels)
    descriptor = FileSeriesDescriptor(_identity(path, component, pixels, affine), str(path), fmt, name,
        pixels.shape[0], ImageKind.COLOR if color else ImageKind.SCALAR,
        component, tuple((*notes, *assumptions)), "RGB" if color else "IMAGE")
    pixels.flags.writeable = False
    if affine is not None:
        affine.flags.writeable = False
    return FileVolume(descriptor, pixels, affine, tuple(assumptions), tuple(label_info), geometry_evidence)


def load_file(path: str | Path, *, cancel=None) -> tuple[FileVolume, ...]:
    path = Path(path).expanduser().resolve()
    lower = path.name.lower()
    if lower.endswith((".nrrd", ".nhdr", ".mha", ".mhd")):
        return _load_itk(path)
    if lower.endswith(VOLUME_SUFFIXES):
        return _load_nibabel(path, cancel=cancel)
    if lower.endswith(RASTER_SUFFIXES):
        return _load_raster(path)
    raise ValueError("Unsupported image format")


def _load_nibabel(path, *, cancel=None):
    import nibabel as nib
    # A displayed/embedded workspace snapshot must not change underneath us when
    # an external process rewrites an uncompressed source or companion file.
    image = nib.load(str(path), mmap=False)
    pixels = np.asanyarray(image.dataobj)  # includes header scaling; no float64 copy
    if pixels.dtype.kind not in "buif" or not 2 <= pixels.ndim <= 5:
        raise ValueError("NIfTI/Analyze/MGH requires real scalar data with 2–5 dimensions")
    header = image.header
    assumptions, notes = [], []
    affine = np.array(image.affine, dtype=float, copy=True)
    geometry_evidence = None
    if hasattr(header, "get_xyzt_units"):
        unit = header.get_xyzt_units()[0]
        factors = {"mm": 1, "meter": 1000, "micron": .001}
        if unit not in factors:
            assumptions.append("Spatial units are unspecified; use millimetres only if correct for this file.")
        affine[:3] *= factors.get(unit, 1)
        factor = factors.get(unit, 1)
        qform_code, sform_code = int(header["qform_code"]), int(header["sform_code"])
        qform = header.get_qform() if qform_code else None
        sform = header.get_sform() if sform_code else None
        lps = np.diag([-1., -1., 1., 1.])

        def normalized_form(value):
            if value is None:
                return None
            value = np.array(value, dtype=float, copy=True)
            value[:3] *= factor
            return lps @ value
        geometry_evidence = SourceGeometryEvidence(
            qform_code, sform_code, normalized_form(qform), normalized_form(sform),
            "sform" if sform_code else "qform" if qform_code else "fallback",
            None if not qform_code or not sform_code else bool(np.allclose(qform, sform, atol=1e-4)))
        if qform_code == 0 and sform_code == 0:
            assumptions.append("No coded qform/sform: coordinates use the header fallback, not a registered patient frame.")
        elif qform_code and sform_code and not geometry_evidence.forms_agree:
            assumptions.append("qform and sform differ; the coded sform is used.")
        notes.append("NIfTI scaling applied; no modality or quantitative units inferred.")
    elif not path.name.lower().endswith((".mgh", ".mgz")):
        assumptions.append("Analyze has no reliable patient frame; review its header-derived RAS coordinates and millimetre spacing.")
    affine = np.diag([-1., -1., 1., 1.]) @ affine
    if pixels.ndim == 2:
        pixels = pixels[:, :, None]
    components = tuple(np.ndindex(pixels.shape[3:])) if pixels.ndim > 3 else ((),)
    if len(components) > 256:
        raise ValueError("More than 256 components: select a smaller time/component subset before importing")
    fmt = "nifti" if isinstance(image, (nib.Nifti1Image, nib.Nifti1Pair, nib.Nifti2Image, nib.Nifti2Pair)) else (
        "mgh" if isinstance(image, nib.MGHImage) else "analyze")
    volumes = tuple(_volume(path, pixels[(slice(None),) * 3 + component].transpose(2, 1, 0),
                         affine, fmt, component, assumptions, notes,
                         geometry_evidence=geometry_evidence) for component in components)
    import json
    for extension in getattr(header, 'extensions', ()):
        if extension.get_code() != 6:
            continue
        try:
            metadata = json.loads(extension.get_content())
        except (ValueError, UnicodeError):
            continue
        if isinstance(metadata, dict) and metadata.get('format') == 'PiriView masked volume':
            if metadata.get('version') != 1 or len(volumes) != 1:
                raise ValueError('Unsupported masked-volume metadata')
            if (not isinstance(metadata.get('frame_uid'), str) or not metadata['frame_uid'].strip()
                    or np.shape(metadata.get('affine_lps')) != (4, 4)
                    or not np.allclose(volumes[0].affine, metadata['affine_lps'], rtol=0, atol=1e-7)):
                raise ValueError('Masked-volume provenance geometry does not match its numerical grid')
            volumes = tuple(replace(v, masked_metadata=metadata, descriptor=replace(v.descriptor,
                modality=metadata['modality'], description=metadata['description'])) for v in volumes)
    if fmt == "nifti" and len(volumes) == 1 and volumes[0].masked_metadata is None:
        metadata = read_export_metadata(path, volumes[0], cancel=cancel)
        if metadata:
            volume = volumes[0]
            volumes = (replace(volume, export_metadata=metadata, descriptor=replace(volume.descriptor,
                modality=metadata.modality, export_metadata_digest=metadata.digest)),)
    return volumes


def _load_itk(path):
    import SimpleITK as sitk
    source = sitk.ReadImage(str(path))
    dimension = source.GetDimension()
    if dimension not in (2, 3, 4):
        raise ValueError("NRRD/MetaImage supports 2D, 3D or separable 4D images")
    direction = np.asarray(source.GetDirection()).reshape(dimension, dimension)
    if dimension == 4 and (not np.allclose(direction[3, :3], 0) or not np.allclose(direction[:3, 3], 0)):
        raise ValueError("Space/time coupled directions cannot be split into spatial components")
    affine = np.eye(4)
    n = min(dimension, 3)
    affine[:n, :n] = direction[:n, :n] @ np.diag(source.GetSpacing()[:n])
    affine[:n, 3] = source.GetOrigin()[:n]
    assumptions, label_info = [], []
    if path.name.lower().endswith((".nrrd", ".nhdr")):
        # ITK retains directions/origin but does not convert NRRD space units
        # (and drops that field from metadata). Read just the textual header.
        header = {}
        with path.open("rb") as stream:
            count = 0
            while True:
                line = stream.readline(65537)
                count += len(line)
                if count > 1024 * 1024 or len(line) > 65536:
                    raise ValueError("NRRD header exceeds the supported metadata size")
                if not line.strip():
                    break
                text = line.decode("utf-8", errors="replace")
                if ":" in text and not text.startswith("#"):
                    key, value = text.split(":", 1)
                    header[key.strip().lower()] = value.strip()
        units = shlex.split(header.get("space units", ""))
        if units:
            factors = {"mm": 1, "millimeter": 1, "millimeters": 1, "cm": 10,
                       "m": 1000, "meter": 1000, "meters": 1000,
                       "um": .001, "micron": .001, "microns": .001, "µm": .001}
            if len(units) < n or any(unit.lower() not in factors for unit in units[:n]):
                raise ValueError("Unsupported NRRD physical space units")
            affine[:n] *= np.array([factors[unit.lower()] for unit in units[:n]])[:, None]
        else:
            assumptions.append("NRRD space units are unspecified; confirm that spacing and origin use millimetres.")
        if "space" not in header or "handed" in header["space"] or "scanner" in header["space"]:
            assumptions.append("NRRD has no anatomical coordinate convention; confirm the reader's LPS interpretation before association.")
        for key in source.GetMetaDataKeys():
            if key.startswith("Segment") and key.endswith("_LabelValue"):
                prefix = key[:-len("LabelValue")]
                try:
                    value = int(source.GetMetaData(key))
                    name = source.GetMetaData(prefix + "Name")
                    color = None
                    if source.HasMetaDataKey(prefix + "Color"):
                        parts = tuple(float(v) for v in source.GetMetaData(prefix + "Color").split())
                        if len(parts) == 3 and all(0 <= v <= 1 for v in parts):
                            color = tuple(round(v * 255) for v in parts)
                    visible = (not source.HasMetaDataKey(prefix + "Visible")
                               or source.GetMetaData(prefix + "Visible") not in ("0", "false", "False"))
                    locked = (source.HasMetaDataKey(prefix + "Locked")
                              and source.GetMetaData(prefix + "Locked") in ("1", "true", "True"))
                    label_info.append((value, name, color, visible, locked))
                except (ValueError, RuntimeError):
                    continue
    pixels = sitk.GetArrayFromImage(source)
    vector = source.GetNumberOfComponentsPerPixel() > 1
    if (vector or dimension == 4) and any(source.HasMetaDataKey(key) for key in ("Segmentation_ContainedRepresentationNames", "Segment0_Layer")):
        raise ValueError("Layered Slicer segmentation is not a scalar labelmap; export individual binary or multiclass labelmaps first")
    notes = ("LPS coordinates from the format reader; source values retained.",)
    if path.name.lower().endswith((".mha", ".mhd")):
        assumptions.append("MetaImage does not establish distance units; confirm that spacing and origin use millimetres.")
    if dimension == 2:
        # A two-dimensional ITK origin/direction does not identify a 3D patient
        # plane. Show the image without inventing a z position or slice spacing.
        affine = None
        assumptions = []
        notes = ("2D source viewing only; no 3D patient plane is declared by this reader.",)
    components = []
    times = range(source.GetSize()[3]) if dimension == 4 else (None,)
    channels = range(source.GetNumberOfComponentsPerPixel()) if vector else (None,)
    for time in times:
        for channel in channels:
            data = pixels if time is None else pixels[time]
            if channel is not None:
                data = data[..., channel]
            if dimension == 2:
                data = data[None, ...]
            component = tuple(i for i in (time, channel) if i is not None)
            fmt = "nrrd" if path.name.lower().endswith((".nrrd", ".nhdr")) else "metaimage"
            components.append(_volume(path, data, affine, fmt, component,
                                      assumptions=assumptions, notes=notes, label_info=label_info))
    return tuple(components)


def _load_raster(path):
    from PIL import Image, ImageOps, ImageSequence
    result = []
    # Frames are retained as distinct files' components, not invented spatial
    # slices. Palette/RGB colors are preserved; grayscale bit depth is retained.
    with Image.open(path) as image:
        frame_count = getattr(image, "n_frames", 1)
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            frame = ImageOps.exif_transpose(frame.copy())
            color = frame.mode not in ("1", "L", "I", "F", "I;16", "I;16B", "I;16L")
            if color:
                rgba = frame.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
                frame = Image.alpha_composite(background, rgba).convert("RGB")
            result.append(_volume(path, np.asarray(frame)[None, ...], None, "raster",
                                 (index,) if frame_count > 1 else (), color=color,
                                 notes=("Pixel coordinates only; no physical spacing or patient geometry.",)))
    return tuple(result)


def file_geometry(volume: FileVolume):
    if volume.affine is None:
        return (), None
    matrix = volume.affine
    column, row, step = (matrix[:3, i] for i in range(3))
    spacing = (float(np.linalg.norm(row)), float(np.linalg.norm(column)))
    orientation = tuple(column / spacing[1]) + tuple(row / spacing[0])
    uid = (volume.masked_metadata['frame_uid'] if volume.masked_metadata else
           "file-grid:" + volume.descriptor.dataset_id)
    frames = tuple(FrameGeometry(tuple(matrix[:3, 3] + i * step), orientation, spacing, uid)
                   for i in range(volume.shape[0]))
    try:
        if len(frames) == 1:
            # Validate the full affine even for one slice; a synthetic next
            # position validates directions, but never becomes an image frame.
            next_frame = FrameGeometry(tuple(matrix[:3, 3] + step), orientation, spacing, uid)
            geometry = validate_volume_geometry((*frames, next_frame))
        else:
            geometry = validate_volume_geometry(frames)
    except ValueError:
        geometry = None
    return frames, geometry


def image_dataset(volume: FileVolume):
    descriptor = volume.descriptor
    frames, geometry = file_geometry(volume)
    if descriptor.kind == ImageKind.COLOR:
        return GridReference(descriptor.dataset_id, descriptor.description, volume.shape,
                             kind=ImageKind.COLOR, color_frames=volume.pixels, modality="RGB")
    metadata = volume.export_metadata
    loaded = LoadedImageDataset(descriptor.dataset_id, descriptor.modality, descriptor.description,
                                volume.pixels, frame_geometries=frames,
                                source_value_semantics=metadata.semantics if metadata else None,
                                quantitative_calibration=metadata.calibration if metadata else None)
    if metadata:
        loaded.pet_units = metadata.pet_units
        loaded.dicom_hu_conflict = metadata.hu_conflict
    evidence = volume.geometry_evidence
    if descriptor.source_format == "nifti" and evidence is not None and not volume.masked_metadata:
        if not (evidence.qform_code or evidence.sform_code):
            loaded.nifti_geometry_warning = "No coded NIfTI qform/sform. Header fallback coordinates require manual alignment review."
        elif any(note.startswith("Spatial units are unspecified") for note in volume.assumptions):
            loaded.nifti_geometry_warning = "Unspecified NIfTI spatial units. Review the assumed millimetre spacing and alignment manually."
        elif evidence.forms_agree is False:
            loaded.nifti_geometry_warning = "NIfTI qform and sform disagree. Inspect the selected sform and review alignment manually."
    loaded.mpr_geometry = geometry
    if geometry is not None:
        loaded.mpr_unavailable_reason = ""
    if volume.masked_metadata:
        from piriview.core.quantities import ValueSemantics
        from piriview.imaging.pet import PetValueUnits
        from piriview.imaging.calibration import QuantitativeCalibration
        m = volume.masked_metadata
        loaded.value_semantics = ValueSemantics(**{**m['semantics'], 'evidence': tuple(m['semantics']['evidence'])})
        loaded.pet_units = PetValueUnits(**m['pet_units'])
        loaded.quantitative_calibration = QuantitativeCalibration.from_record(tuple(m['calibration'])) if m['calibration'] else None
        loaded.masked_metadata = m
        if not m.get('display_defaults'):
            # Recover dev197 bundles too, once during decode rather than slices.
            from piriview.rendering.window_level import masked_display_defaults
            m = dict(m, display_defaults=masked_display_defaults(loaded.volume,m['window_center'],m['window_width'],
                ct=loaded.value_semantics.unit_code=='HU'))
            loaded.masked_metadata = m
        defaults=m['display_defaults']
        try:
            wc,ww=float(defaults['window_center']),float(defaults['window_width'])
            indices=defaults['initial_indices']
            if (not np.isfinite((wc,ww)).all() or ww<=0 or len(indices)!=3
                    or any(type(v) is not int or not 0<=v<n for v,n in zip(indices,loaded.shape))):
                raise ValueError('Invalid masked-volume display defaults')
        except (KeyError,TypeError,OverflowError) as error:
            raise ValueError('Invalid masked-volume display defaults') from error
        # Keep source fields stable for dev197 project fingerprints. Recovered
        # display defaults are separate presentation hints, never source identity.
        loaded.window_center, loaded.window_width = m['window_center'], m['window_width']
        loaded.photometric_interpretation = m['photometric_interpretation']
    return loaded
