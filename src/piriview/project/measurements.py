"""Explicit measurement-kind encoding; unknown future payloads are never dropped."""
from dataclasses import asdict
from piriview.measurements import DistanceAnnotation, MeasurementPlane, MeasurementService
from piriview.measurements.models import MeasurementView, MeasurementAssociation, MeasurementDisplay, MeasurementFusion, SmartAddition, RoiAnnotation, ROI_KINDS, RoiAnalysis, GraphicAnnotation, GRAPHIC_KINDS
from piriview.core.fusion import FusionDisplay
from piriview.core.oblique import ObliqueStack
from piriview.core.roi import RoiAssistance
from piriview.core.provenance import attribution_from_dict


def encode_measurements(records):
    return [{k:v for k,v in {"analysis": None, "extra_contours": (), **asdict(a), "kind": a.kind}.items()
             if k!='surface' or v is not None} for a in MeasurementService.validate_records(records)]


def decode_view(view):
    if view is None:
        return None
    if not isinstance(view, dict) or not {"orientation", "slice_index", "oblique", "display", "fusion"} <= set(view) or set(view)-{"orientation", "slice_index", "oblique", "display", "fusion", "plane"}:
        raise ValueError("Invalid measurement recall data")
    plane=view.get('plane')
    if plane is not None and (not isinstance(plane,dict) or set(plane)!={'origin','row_step','column_step','shape'}):
        raise ValueError('Invalid derived measurement sampling plane')
    stack, display = view["oblique"], view["display"]
    if stack is not None and not isinstance(stack, dict):
        raise ValueError("Invalid measurement recall stack")
    if display is not None and (not isinstance(display, dict) or set(display) != set(MeasurementDisplay.__dataclass_fields__)):
        raise ValueError("Invalid measurement display snapshot")
    fusion = view["fusion"]
    if fusion is not None:
        if not isinstance(fusion, dict) or set(fusion) != {"dataset_id", "overlay_source_id", "display"} or not isinstance(fusion["display"], dict):
            raise ValueError("Invalid measurement fusion snapshot")
        fusion = MeasurementFusion(fusion["dataset_id"], fusion["overlay_source_id"], FusionDisplay(**fusion["display"]))
    return MeasurementView(view["orientation"], view["slice_index"], ObliqueStack(**stack) if stack is not None else None,
                           MeasurementDisplay(**display) if display is not None else None, fusion,
                           MeasurementPlane(**view["plane"]) if view.get("plane") is not None else None)


def decode_analysis(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != set(RoiAnalysis.__dataclass_fields__) or
            not isinstance(value["options"], dict) or set(value["options"]) != set(RoiAssistance.__dataclass_fields__)):
        raise ValueError("Invalid ROI analysis conditions")
    additions = value["additions"]
    if not isinstance(additions, (tuple, list)) or len(additions) > 256 or any(
            not isinstance(a, dict) or set(a) != set(SmartAddition.__dataclass_fields__) or not isinstance(a["options"], dict) for a in additions):
        raise ValueError("Invalid Smart additions")
    return RoiAnalysis(**{**value, "options": RoiAssistance(**value["options"]), "view": decode_view(value["view"]),
                          "additions": tuple(SmartAddition(**{**a, "options": RoiAssistance(**a["options"]), "view": decode_view(a["view"])}) for a in additions)})


def decode_measurements(payload):
    if not isinstance(payload, list) or len(payload) > 10000:
        raise ValueError("Invalid measurement list")
    records = []
    for item in payload:
        if (not isinstance(item, dict) or set(item)-{"association", "visible", "surface"} != {"kind", "annotation_id", "source_id", "name", "plane", "points", "label_position", "note", "view", "analysis", "extra_contours", "created_by"}
                or item["kind"] not in ("distance", *ROI_KINDS, *GRAPHIC_KINDS) or not isinstance(item["plane"], dict)
                or set(item["plane"]) != {"origin", "row_step", "column_step", "shape"}):
            raise ValueError("Unsupported or incomplete measurement record")
        view, analysis = decode_view(item["view"]), decode_analysis(item["analysis"])
        cls = DistanceAnnotation if item["kind"] == "distance" else GraphicAnnotation if item["kind"] in GRAPHIC_KINDS else RoiAnnotation
        if cls is not RoiAnnotation and (analysis is not None or item["extra_contours"]):
            raise ValueError("Non-ROI annotation cannot contain ROI analysis")
        extra = ({"kind": item["kind"], "analysis": analysis, "extra_contours": item["extra_contours"]} if cls is RoiAnnotation else
                 {"kind": item["kind"]} if cls is GraphicAnnotation else {})
        extra["created_by"] = attribution_from_dict(item["created_by"])
        try: extra['association'] = MeasurementAssociation(**item['association']) if item.get('association') is not None else None
        except (TypeError, ValueError): extra['association'] = None
        extra['visible'] = item.get('visible', True) if type(item.get('visible', True)) is bool else True
        if item.get('surface') is not None:
            from piriview.measurements.surface import MeasurementSurface
            if cls is GraphicAnnotation:raise ValueError('Unsupported surface graphic')
            extra['surface']=MeasurementSurface(**item['surface'])
        records.append(cls(item["annotation_id"], item["source_id"], item["name"],
                       MeasurementPlane(**item["plane"]), item["points"], item["label_position"], item["note"], view,
                       **extra))
    return MeasurementService.validate_records(records)
