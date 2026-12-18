"""Read-only annotation projection onto the exact current physical plane."""
from math import dist
from .models import DistanceOverlay, DistanceAnnotation, RoiAnnotation, GraphicAnnotation
from .dimensions import dimensions
from .roi import outline, control_points
from .statistics import projection_caption
from piriview.preferences.models import MeasurementAppearance


def summary(item):
    if isinstance(item, GraphicAnnotation):
        return "Text box" if item.kind == "text" else "Arrow"
    return f"{item.length_mm:.2f} mm" if isinstance(item, DistanceAnnotation) else f"{item.kind.title()} ROI"


def label_text(item, appearance, statistics=None, *, editing=False):
    if getattr(item,'surface',None) is not None:
        from .roi import analytic_area,perimeter_mm
        title=item.surface.representation.title()+' CPR'
        text=(f'CPR line length: {item.length_mm:.2f} mm' if isinstance(item,DistanceAnnotation) else
              'Release to update CPR surface ROI' if editing else
              f'CPR surface area: {analytic_area(item):.2f} mm²\nPerimeter: {perimeter_mm(item):.2f} mm')
        slab=item.surface.slab_mode
        if slab!='thin':text+=f'\n{slab.upper()} {item.surface.thickness_mm:g} mm · nominal centre surface'
        return f'{item.name}\n{title}\n{text}'
    if isinstance(item, GraphicAnnotation):
        return item.note or (item.name if item.kind == "text" or appearance.show_name else "")
    fields = [(appearance.show_name, item.name)]
    if isinstance(item, DistanceAnnotation):
        fields.append((appearance.show_distance, f"{item.length_mm:.2f} mm"))
    elif editing:
        fields.append((True, "Release to update ROI"))
    elif statistics is not None:
        try:
            result = statistics.get(item)
        except ValueError as error:
            return f"{item.name}\nStatistics unavailable: {error}"
        fields += [(appearance.show_area, f"Area {result.area_mm2:.2f} mm²"),
                   (appearance.show_count, f"Pixels {result.count}")]
        if item.kind == "circle":
            radius = dist(*item.points)
            fields += [(appearance.show_radius, f"Radius {radius:.2f} mm"),
                       (appearance.show_diameter, f"Diameter {2*radius:.2f} mm")]
        for title, layer in result.layers or (("", result),):
            intensity = [(appearance.show_mean, "Mean", layer.mean),
                         (appearance.show_sd, "SD", layer.standard_deviation),
                         (appearance.show_min, "Min", layer.minimum), (appearance.show_max, "Max", layer.maximum)]
            if any(enabled for enabled, _, _ in intensity):
                if title:
                    fields.append((True, f"{title} · {layer.units}"))
                fields += [(enabled, f"{name} {value:.4g}") for enabled, name, value in intensity if value is not None]
                if not title or layer.mean is None:
                    fields.append((True, layer.unavailable or (layer.units if layer.mean is not None else "No finite scalar samples" if layer.units else "Area only · no scalar image")))
                if layer.units and layer.finite_count != layer.count:
                    fields.append((True, f"Finite {layer.finite_count}/{layer.count}"))
    if isinstance(item, RoiAnnotation) and not editing and appearance.show_roi_dimensions:
        size = dimensions(item)
        fields += [(True, f"Longest span {size.length_mm:.2f} mm"), (True, f"Perp. width {size.width_mm:.2f} mm")]
    # Projection provenance is essential whenever text is visible, regardless of
    # optional statistics. A slab does not identify depth or measure a 3D volume.
    fields.append((appearance.show_note, item.note))
    text = [value for enabled, value in fields if enabled and value]
    caption = projection_caption(item.view)
    if text and caption:
        text.append(caption)
    return "\n".join(text)


def project_distances(service, target, appearance=None, statistics=None, editing_id=None):
    if target is None:
        return ()
    draft = service.draft
    appearance = appearance or MeasurementAppearance()
    def pixel(point):
        return target.plane.geometry.pixel_coordinates(point)[:2]
    def projected(item, is_draft=False, editing=False):
        points = tuple(pixel(p) for p in item.points)
        roi = isinstance(item, RoiAnnotation)
        size = dimensions(item) if roi and not editing and appearance.show_roi_axes and getattr(item,'surface',None) is None else None
        return DistanceOverlay(item.annotation_id, points[0], points[-1], label_text(item, appearance, statistics, editing=editing),
                               is_draft or item.annotation_id == service.selected_id, is_draft,
                               pixel(item.label_position) if item.label_position is not None else None,
                               tuple(pixel(p) for p in outline(item)) if roi else (),
                               tuple(pixel(p) for p in control_points(item)) if roi else (), item.kind,
                               tuple(tuple(pixel(p) for p in contour) for contour in item.extra_contours) if roi else (),
                               item.kind not in ("magnetic", "smart", "text") or item.annotation_id == editing_id,
                               tuple((pixel(a), pixel(b), text) for (a, b), text in ((size.length_line, "L"), (size.width_line, "W"))) if size else ())
    output = []
    for item in service.records(target.source_id):
        if not item.visible:continue
        if (item.association and target.association and
                (item.association.namespace, item.association.case_id, item.association.owner_id) !=
                (target.association.namespace, target.association.case_id, target.association.owner_id)):continue
        if draft is not None and draft.annotation_id == item.annotation_id:
            continue
        from .service import _compatible_surface
        if item.plane.coplanar(target.plane) and _compatible_surface(item,target):
            output.append(projected(item))
    if draft and draft.target.source_id == target.source_id and draft.target.plane.coplanar(target.plane) and (
            draft.target.surface is None and target.surface is None or draft.target.surface is not None and draft.target.surface.compatible(target.surface)):
        candidate = service.candidate() if draft.endpoint!='path' or draft.ready else None
        if candidate is not None and (draft.endpoint != "path" or draft.ready):
            output.append(projected(candidate, True, isinstance(candidate, RoiAnnotation) and draft.endpoint != "label" and not draft.ready))
        else:
            points = tuple(pixel(p) for p in draft.points)
            contour = (*points, *(pixel(p) for p in draft.preview_path[1:])) if draft.preview_path else (
                (*points, pixel(draft.preview_point)) if draft.preview_point is not None else points)
            text = (f"{dist(*draft.points):.2f} mm" if draft.kind == "distance" and appearance.show_distance else
                    "Enter / double-click to close" if draft.kind in ("polygon", "magnetic") else "")
            if draft.kind=='distance' and draft.target.surface:
                try:text=f'CPR line length: {draft.target.surface.trace(draft.points):.2f} mm'
                except ValueError:text='Calibrated CPR length unavailable'
            output.append(DistanceOverlay(draft.annotation_id, points[0], points[-1], text, True, True,
                                          outline=contour if draft.kind not in ("distance", "arrow", "text") else (), handles=points, kind=draft.kind))
    return tuple(output)
