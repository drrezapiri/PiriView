"""Resolve a historical measurement plane using the original image geometry."""
from dataclasses import asdict
import numpy as np
from piriview.imaging.mpr import extract_plane, plane_count
from piriview.imaging.oblique import build_stack, plane_geometry, validate_stack
from .models import MeasurementPlane, MeasurementView


def geometry_for_view(dataset, view):
    if view.orientation == "plane":return view.plane
    if view.orientation == "oblique":
        validate_stack(dataset, view.oblique)
        return MeasurementPlane.from_geometry(plane_geometry(view.oblique, view.slice_index), view.oblique.shape)
    image = extract_plane(dataset, view.orientation, view.slice_index)
    if image.geometry is None:
        raise ValueError("Measurement recall requires valid image geometry")
    return MeasurementPlane.from_geometry(image.geometry, image.pixels.shape[:2])


def resolved_view(dataset, annotation):
    if getattr(annotation,'surface',None) is not None:
        raise ValueError('A CPR surface requires its derived reconstruction adapter, not planar recall')
    if annotation.view is not None:
        plane = geometry_for_view(dataset, annotation.view)
        if not plane.coplanar(annotation.plane):
            raise ValueError("Measurement recall does not match its physical plane")
        return annotation.view
    # Format 4 saved physical planes but no historical stack. Recover an exact
    # native plane where possible, otherwise a scrollable coplanar oblique stack.
    for orientation in (("axial", "coronal", "sagittal") if dataset.mpr_geometry is not None else ("axial",)):
        count = plane_count(dataset, orientation)
        first = extract_plane(dataset, orientation, 0)
        if first.geometry is None:
            continue
        if dataset.mpr_geometry is None:
            candidates = range(count)  # Irregular/single-frame axial geometry.
        elif count > 1:
            second = extract_plane(dataset, orientation, 1)
            normal = annotation.plane.normal
            step = np.dot(np.asarray(second.geometry.origin)-first.geometry.origin, normal)
            if abs(step) < 1e-8:
                continue
            index = int(round(float(np.dot(np.asarray(annotation.plane.origin)-first.geometry.origin, normal) / step)))
            candidates = (index,)
        else:
            candidates = (0,)
        for index in candidates:
            if 0 <= index < count:
                view = MeasurementView(orientation, index)
                if geometry_for_view(dataset, view).coplanar(annotation.plane):
                    return view
    plane = annotation.plane
    centre = plane.geometry.patient_point(*(float((n-1)/2) for n in plane.shape))
    stack = build_stack(dataset, centre, plane.column_step, plane.row_step)
    view = MeasurementView("oblique", int(round(-stack.first_mm/stack.step_mm)), stack)
    if not geometry_for_view(dataset, view).coplanar(plane):
        raise ValueError("Cannot recover the measurement's physical plane")
    return view


def recall_context(dataset, annotation, context):
    view = resolved_view(dataset, annotation)
    if annotation.view is not None and annotation.view.orientation == 'plane':
        from dataclasses import replace
        view = replace(resolved_view(dataset, replace(annotation, view=None)), display=annotation.view.display)
    result = dict(context)
    indices = dict(result.get("orientation_indices", {}))
    if result.get("slice") is not None:
        indices[result["orientation"]] = result["slice"]
    indices[view.orientation] = view.slice_index
    result.update(orientation=view.orientation, slice=view.slice_index, orientation_indices=indices,
                  slice_count=view.oblique.count if view.oblique else plane_count(dataset, view.orientation),
                  zoom=1., pan=(0., 0.))
    if view.display is not None:
        display = asdict(view.display)
        # CT-referenced annotations can also be recalled in fusion cells. Apply
        # PET settings only when both the measurement and addressed cell have them.
        if display["pet_min"] is None or context.get("pet_min") is None:
            for key in ("pet_min", "pet_max", "pet_colormap"):
                display.pop(key)
        if display["window_center"] is None:
            display.pop("window_center")
            display.pop("window_width")
        result.update(display)
    else:
        # Pre-dev31 rulers were created only with Slab Off. Their W/L was not saved.
        result["slab_mode"] = "Off"
    if view.oblique:
        result["oblique"] = asdict(view.oblique)
    if view.fusion:
        result["fusion_display"] = asdict(view.fusion.display)
    return result


def sample_saved_plane(dataset, plane):
    from piriview.imaging.resampling import sample_plane
    from piriview.imaging.transforms import RigidTransform
    if dataset.mpr_geometry is None or np.prod(plane.shape) > 1_000_000:
        raise ValueError('Derived measurement plane requires a bounded regular source grid')
    return sample_plane(dataset.volume, dataset.mpr_geometry, plane.geometry, plane.shape, RigidTransform())
