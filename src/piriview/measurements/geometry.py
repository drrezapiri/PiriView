"""Validate annotation coordinates against their original image geometry."""
from piriview.imaging.geometry import PlaneGeometry, frame_basis
from .models import MeasurementPlane, RoiAnnotation
from .roi import boundary_points
import numpy as np


def contains_points(dataset, plane, points, margin=.5):
    basis = dataset.mpr_geometry
    if basis is not None:
        # Batch the same physical-to-voxel solve for bounded surface quadrature;
        # one solve per point made large completed regions unnecessarily slow.
        values=np.asarray(points,dtype=float).reshape(-1,3)
        steps=np.column_stack((basis.slice_step,basis.row_step,basis.column_step))
        coordinates=np.linalg.solve(steps,(values-basis.origin).T).T
        return bool(np.isfinite(coordinates).all() and np.all(coordinates>=-margin-1e-6)
                    and np.all(coordinates<=np.asarray(dataset.shape)-1+margin+1e-6))
    # A valid single axial frame still supports millimetres without a regular volume.
    for frame in dataset.frame_geometries:
        try:
            origin, row, column = frame_basis(frame)
            geometry = PlaneGeometry(tuple(origin), tuple(row), tuple(column))
            source = MeasurementPlane.from_geometry(geometry, dataset.shape[1:])
        except (ValueError, TypeError):
            continue
        if plane.coplanar(source) and all(
                all(-.5 - 1e-6 <= v <= n - .5 + 1e-6 for v, n in zip(geometry.pixel_coordinates(p)[:2], source.shape)) for p in points):
            return True
    return False


def validate_measurement_sources(imaging, records):
    from .recall import resolved_view
    for item in records:
        if imaging.series_by_id(item.source_id) is None or imaging.reference_id(item.source_id) != item.source_id:
            raise ValueError("Measurement source must identify an original image/grid")
        dataset = imaging.load_reference(item.source_id)
        if getattr(item,'surface',None) is not None:
            if not contains_annotation(dataset,item):raise ValueError('CPR measurement is outside its saved source surface')
            continue
        if not contains_annotation(dataset, item):
            raise ValueError("Measurement geometry lies outside its original source footprint")
        view = resolved_view(dataset, item)
        analysis = getattr(item, "analysis", None)
        analysis_views = ((analysis.view, analysis.control_points), *((a.view, (a.seed,)) for a in analysis.additions)) if analysis else ()
        for snapshot in (view, *(v for v, _ in analysis_views)):
            fusion = snapshot.fusion if snapshot else None
            if fusion:
                descriptor = imaging.fusion_descriptor(fusion.dataset_id)
                if descriptor is None or (descriptor.base_dataset_id, descriptor.overlay_dataset_id) != (item.source_id, fusion.overlay_source_id):
                    raise ValueError("Measurement fusion sources do not match the saved recipe")
        if isinstance(item, RoiAnnotation):
            if view.display is None:
                raise ValueError("ROI statistics require saved sampling and display conditions")
            if item.analysis is not None:
                from .recall import geometry_for_view
                for sampling_view, controls in analysis_views:
                    original = geometry_for_view(dataset, sampling_view)
                    if (not original.coplanar(item.plane) or not contains_points(dataset, original, controls) or
                            any(original.geometry.pixel_coordinates(p)[2] > 1e-4 or
                                any(not -.5-1e-6 <= v <= n-.5+1e-6 for v, n in zip(original.geometry.pixel_coordinates(p)[:2], original.shape))
                                for p in controls)):
                        raise ValueError("ROI guidance anchors do not match their original source plane")
                    if sampling_view.display.slab_mode != "Off" and dataset.mpr_geometry is None:
                        raise ValueError("ROI guidance slab requires a regular source volume")
        if view.display is not None and view.display.slab_mode != "Off" and dataset.mpr_geometry is None:
            raise ValueError("Measurement slab requires a regular source volume")


def contains_annotation(dataset, item):
    surface=getattr(item,'surface',None)
    if surface is not None:
        try:
            points=np.concatenate((surface.world(item.points),surface.sampled_domain(item.points,isinstance(item,RoiAnnotation))))
            return contains_points(dataset,item.plane,points,margin=0.)
        except ValueError:return False
    from .recall import geometry_for_view
    plane = geometry_for_view(dataset, item.view) if item.view is not None else item.plane
    points = boundary_points(item, dataset, plane)
    return (contains_points(dataset, item.plane, points) and plane.coplanar(item.plane) and
            all(all(-.5-1e-6 <= v <= n-.5+1e-6 for v, n in zip(plane.geometry.pixel_coordinates(p)[:2], plane.shape))
                for p in points))


def clamp_translation(dataset, plane, points, delta):
    """Keep both endpoints in the source and current footprint without resizing."""
    delta = np.asarray(delta, dtype=float)
    coordinates = [(plane.geometry.pixel_coordinates(p)[:2], plane.geometry.pixel_coordinates(np.asarray(p)+delta)[:2], plane.shape)
                   for p in points]
    if dataset.mpr_geometry is not None:
        basis = dataset.mpr_geometry
        coordinates += [(basis.voxel_coordinates(p), basis.voxel_coordinates(np.asarray(p)+delta), dataset.shape) for p in points]
    fraction = 1.
    for before, after, shape in coordinates:
        for start, end, size in zip(before, after, shape):
            step = end-start
            if step > 1e-12:
                fraction = min(fraction, (size-.5-start)/step)
            elif step < -1e-12:
                fraction = min(fraction, (-.5-start)/step)
    return tuple(float(v) for v in delta*max(0., fraction))
