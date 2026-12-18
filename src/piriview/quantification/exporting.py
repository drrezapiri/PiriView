"""Atomic research-profile CSV-package and XLSX exports of immutable results."""
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import StringIO
from pathlib import Path
import csv
import json
import math
import os
import re
import tempfile
from uuid import uuid4
import zipfile

from piriview.core.provenance import UserIdentity, utc_now_iso
from piriview.quantification.registry import definitions, resolve
from piriview.quantification.runs import AnalysisResult, canonical_bytes


SCHEMA_VERSION = "2.0"
PROFILE_ID = "named_statistics"
PROFILE_VERSION = "2"
TEXT_ENCODING = "apostrophe_prefix_v1"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_HEADLINES = frozenset((
    "region_count", "volume_mm3", "area_mm2", "mean", "minimum", "maximum",
    "axial_max_length_mm", "coronal_max_length_mm", "sagittal_max_length_mm",
    "obb_long_axis_mm", "obb_intermediate_axis_mm", "obb_short_axis_mm",
))


class ExportCancelled(Exception):
    pass


@dataclass(frozen=True)
class ExportRecord:
    export_id: str
    exported_at: str
    format: str
    path: str
    byte_count: int
    sha256: str
    result_digest: str
    profile_id: str
    profile_version: str
    freshness_at_export: str
    exported_by_user_id: str


def _check(cancel):
    if cancel is not None and cancel():
        raise ExportCancelled("Statistics export cancelled")


def _aliases(result):
    sources = {item.source_key: f"Source {index+1}" for index, item in enumerate(result.spec.sources)}
    regions = {item.region_key: ("ROI" if item.owner_kind == "measurement" else "Segment") + f" {index+1}"
               for index, item in enumerate(result.spec.regions)}
    return sources, regions


def scope_name(scope):
    if scope.kind == "oblique_plane":
        parts=scope.scope_id.split(':')
        context=(f"Cell {parts[1][4:]} · {parts[2]} · Slice {parts[3][5:]} · " if len(parts)==5 and parts[1].startswith('cell') and parts[3].startswith('slice') else '')
        return context+"Image plane · nearest labels / linear values"
    if scope.kind == "volume":
        return "Whole volume"
    if scope.kind.startswith("native_"):
        orientation = {"z": "Axial", "y": "Coronal", "x": "Sagittal"}[scope.axis]
        return (f"{orientation} slice {scope.indices[0]+1}" if scope.kind == "native_slice" else
                f"{orientation} stack {scope.indices[0]+1}-{scope.indices[-1]+1}")
    return "Saved ROI plane" if scope.slab_mode == "Off" else f"Saved ROI {scope.slab_mode} slab"


def region_names(result, key):
    """Use captured separate names; never guess by splitting historical text."""
    for name, rows in result.spec.extensions:
        if name == "region_names_v1":
            for region, segmentation, label in rows:
                if region == key:
                    return segmentation, label
    region = next(r for r in result.spec.regions if r.region_key == key)
    if region.owner_kind == "measurement":
        return "Saved ROI", dict(result.region_metadata)[key]
    return "Not recorded separately", dict(result.region_metadata)[key]


def calculation_time(value):
    from datetime import datetime
    return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S UTC")


def _unit_label(value):
    return {"mm2":"mm²", "mm3":"mm³", "index_0":"0-based index", "voxel":"voxels",
            "pixel":"pixels", "source_value":"source values", "source_value^2":"source values²"}.get(value,value)


def _row_identity(result, source, region, scope):
    segmentation, label = region_names(result, region)
    return {"Series name":dict(result.source_metadata).get(source,"Geometry only"),
            "Segmentation name":segmentation, "Label name":label,
            "Scope":scope_name(next(s for s in result.spec.scopes if s.scope_id == scope)),
            "Calculated at (UTC)":calculation_time(result.finished_at)}


def _result_rows(result, *, summary=False):
    from .units import metric_unit_label
    rows = []
    for item in result.metrics:
        if summary and item.metric_id not in _HEADLINES:
            continue
        definition = resolve(item.metric_id, item.method_version)
        rows.append({**_row_identity(result,item.source_key,item.region_key,item.scope_id),
            "Measurement":definition.label, "Value":item.value, "Unit":metric_unit_label(result, item),
            "Status":item.status, "Reason":(item.reason or "").replace("_"," ")})
    return rows


def _source_rows(result):
    from .presentation import recorded_modalities
    from .units import quantitative_status
    from piriview.core.quantities import value_unit_label
    modalities = recorded_modalities(result.spec)
    names = dict(result.source_metadata)
    return [{"Series name": names[source.source_key],
             'Modality': modalities.get(source.source_key, ''),
             "Quantity": source.semantics.quantity, "Unit": value_unit_label(source.semantics),
             "Quantitative status": quantitative_status(source.semantics),
             "Slices": source.grid.shape_zyx[0], "Rows": source.grid.shape_zyx[1],
             "Columns": source.grid.shape_zyx[2],
             "Affine XYZ to LPS (mm)": json.dumps(source.grid.affine_xyz_to_lps_mm, separators=(",", ":")),
             "Mapping": source.semantics.mapping_id or "", "Mapping version": source.semantics.mapping_version or "",
             "Mapping applied": source.semantics.mapping_applied,
             "Mapping evidence": json.dumps(source.semantics.evidence, ensure_ascii=False)}
            for source in result.spec.sources] or [{"Series name":"Geometry only", 'Modality': '', "Quantity":"none",
                "Unit":"No image values", "Quantitative status":"Geometry only; no intensity measurement",
                "Slices":None, "Rows":None, "Columns":None,
                "Affine XYZ to LPS (mm)":"", "Mapping":"", "Mapping version":"", "Mapping applied":False,
                "Mapping evidence":"[]"}]


def _dictionary_rows():
    fields = (
        *((name, description, "text") for name, description in (
            ("Series name", "Original series name recorded at calculation time"),
            ("Segmentation name", "Recorded segmentation name; old unsplit records explicitly marked unknown"),
            ("Label name", "Recorded label name (legacy combined name when no separate names were captured)"),
            ("Calculated at (UTC)", "UTC time of calculation; reuse preserves this time"),
            ("Scope", "Physical scope of this measurement"), ("Measurement", "Readable metric name"),
            ("Unit", "Readable unit"), ("Status", "ok, unavailable or error"), ("Reason", "Reason when unavailable"))),
        ("Value", "Full precision numeric value; empty if unavailable", "number"),
        ("cumulative_count", "Cumulative finite count through this bin, including underflow", "integer"),
        ("cumulative_fraction", "Cumulative count divided by all finite samples; overflow is beyond the last bin", "number"),
        ("run_id", "Opaque analysis-run identifier", "text"),
        ("source_key", "Opaque source identifier; blank for geometry-only analysis", "text"),
        ("source", "Recorded series name", "text"),
        ("region_key", "Opaque segment or ROI identifier", "text"),
        ("region", "Legacy combined region name", "text"),
        ("region_kind", "segmentation or measurement", "text"),
        ("scope_id", "Opaque analysis-scope identifier", "text"),
        ("scope", "Human-readable analysis scope", "text"),
        ("metric_id", "Stable metric identifier", "text"),
        ("metric_name", "Human-readable metric name", "text"),
        ("method_version", "Version of the metric method", "text"),
        ("value", "Full-precision numeric value; blank when unavailable", "number"),
        ("unit_code", "Machine-readable unit", "text"),
        ("status", "ok, unavailable or error", "text"),
        ("reason", "Machine-readable missing/error reason", "text"),
        ("started_at", "UTC analysis start timestamp", "text"),
        ("finished_at", "UTC analysis completion timestamp", "text"),
        ("software_version", "PiriView version that calculated the result", "text"),
        ("result_digest", "SHA-256 digest of the immutable analysis result", "text"),
        ("component_key", "Opaque source-component identifier", "text"),
        ("quantity", "Original scalar quantity code", "text"),
        ("unit_label", "Human-readable original scalar unit", "text"),
        ("shape_z", "Original source depth", "integer"),
        ("shape_y", "Original source row count", "integer"),
        ("shape_x", "Original source column count", "integer"),
        ("affine_xyz_to_lps_mm_json", "Row-major physical source affine", "text"),
        ("mapping_id", "Applied quantitative mapping identifier", "text"),
        ("mapping_version", "Applied quantitative mapping version", "text"),
        ("mapping_applied", "Whether the declared quantitative mapping was applied", "boolean"),
        ("evidence_json", "Profile-filtered scalar-semantics evidence", "text"),
        ("record_kind", "Provenance record type", "text"),
        ("record_key", "Opaque provenance record identifier", "text"),
        ("payload_json", "Profile-filtered canonical provenance JSON", "text"),
    )
    rows = [{"field_id": key, "metric_id": "", "method_version": "", "label": key,
             "definition": description, "value_type": kind, "unit_rule": "", "missing_policy": ""}
            for key, description, kind in fields]
    rows.extend({"field_id": "", "metric_id": item.metric_id, "method_version": item.method_version,
                 "label": item.label, "definition": item.definition, "value_type": item.value_type,
                 "unit_rule": item.unit_rule, "missing_policy": item.missing_policy}
                for item in definitions())
    return rows


def _safe_attribution(value):
    return {"user_id": value.user_id, "recorded_at": value.recorded_at, "origin": value.origin}


def _analysis_payload(result):
    return {
        "schema_version": result.schema_version,
        "run_id": result.run_id,
        "source_names": result.source_metadata,
        "region_names": tuple((r.region_key, *region_names(result, r.region_key)) for r in result.spec.regions),
        "result_digest": result.result_digest,
        "started_at": result.started_at,
        "finished_at": result.finished_at,
        "software_version": result.software_version,
        "analysis_user": _safe_attribution(result.analysis_user),
        "spec": {
            "schema_version": result.spec.schema_version,
            "spec_id": result.spec.spec_id,
            "spec_digest": result.spec.spec_digest,
            "preset_id": result.spec.preset_id,
            "preset_version": result.spec.preset_version,
            "histogram": asdict(result.spec.histogram) if result.spec.histogram else None,
            "bindings": result.spec.bindings,
            "metrics": tuple(asdict(item) for item in result.spec.metrics),
            "sampling_policy": result.spec.sampling_policy,
            "coverage_policy": result.spec.coverage_policy,
            "spatial_sampling": dict(result.spec.extensions).get("spatial_sampling_v1", ()),
            "binding_metrics": dict(result.spec.extensions).get("binding_metrics_v1", ()),
            "source_modalities": dict(result.spec.extensions).get("source_modalities_v1", ()),
            "clinical_sampling": dict(result.spec.extensions).get("clinical_sampling_v1", ()),
            "sources": tuple({"source_key": item.source_key, "component_key": item.component_id,
                              "content_fingerprint": item.content_fingerprint, "revision": item.revision,
                              "grid": asdict(item.grid),
                              "semantics": {"quantity": item.semantics.quantity,
                                            "unit_code": item.semantics.unit_code,
                                            "unit_label": item.semantics.unit_label,
                                            "evidence": item.semantics.evidence,
                                            "mapping_id": item.semantics.mapping_id,
                                            "mapping_version": item.semantics.mapping_version,
                                            "mapping_applied": item.semantics.mapping_applied}}
                             for item in result.spec.sources),
            "regions": tuple({"region_key": item.region_key, "owner_kind": item.owner_kind,
                              "label_value": item.label_value, "measurement_id": item.measurement_id,
                              "revision": item.revision, "geometry_fingerprint": item.geometry_fingerprint,
                              "anchor_source_key": item.anchor_source_key,
                              "creator": _safe_attribution(item.creator),
                              "last_edited_by": _safe_attribution(item.last_edited_by) if item.last_edited_by else None}
                             for item in result.spec.regions),
            "scopes": tuple(asdict(item) for item in result.spec.scopes),
        },
        "metrics": tuple(asdict(item) for item in result.metrics),
        "histograms": tuple(asdict(item) for item in result.histograms),
        "warnings": tuple(item for item in result.warnings if re.fullmatch(r"[a-z0-9_]+", item)),
    }


def _provenance_rows(result, export_payload):
    rows = [{"run_id": result.run_id, "record_kind": "analysis", "record_key": result.run_id,
             "payload_json": canonical_bytes(_analysis_payload(result)).decode("utf-8")}]
    for region in result.spec.regions:
        payload = {"region_key": region.region_key, "owner_kind": region.owner_kind,
                   "label_value": region.label_value, "measurement_id": region.measurement_id,
                   "revision": region.revision, "geometry_fingerprint": region.geometry_fingerprint,
                   "anchor_source_key": region.anchor_source_key, "creator": _safe_attribution(region.creator),
                   "last_edited_by": _safe_attribution(region.last_edited_by) if region.last_edited_by else None}
        rows.append({"run_id": result.run_id, "record_kind": "region", "record_key": region.region_key,
                     "payload_json": canonical_bytes(payload).decode("utf-8")})
    from .spatial import recorded_sampling
    for key, sampling in recorded_sampling(result.spec).items():
        payload = {"source_key": key[0], "region_key": key[1], "scope_id": key[2],
                   "direction": "region_anchor_lps_to_source_lps", "sampling": asdict(sampling),
                   "source_support": "voxel_centres_tolerance_1e-7", "coverage_policy": "require_complete"}
        rows.append({"run_id": result.run_id, "record_kind": "spatial_sampling", "record_key": key[2],
                     "payload_json": canonical_bytes(payload).decode("utf-8")})
    from .clinical import recorded_clinical
    for key, clinical in recorded_clinical(result.spec).items():
        rows.append({"run_id": result.run_id, "record_kind": "clinical_sampling", "record_key": key[2],
                     "payload_json": canonical_bytes({"source_key":key[0], "region_key":key[1],
                         "scope_id":key[2], "clinical":asdict(clinical),
                         "suv_peak_method":"1 mL sphere; 1 mm midpoint quadrature; region lattice centres; full source support; outside mask allowed"}).decode("utf-8")})
    for scope in result.spec.scopes:
        rows.append({"run_id": result.run_id, "record_kind": "scope", "record_key": scope.scope_id,
                     "payload_json": canonical_bytes(scope).decode("utf-8")})
    rows.append({"run_id": result.run_id, "record_kind": "export",
                 "record_key": export_payload["export_id"],
                 "payload_json": canonical_bytes(export_payload).decode("utf-8")})
    return rows


def _histogram_rows(result):
    from piriview.core.quantities import value_unit_label
    rows = []
    for histogram in result.histograms:
        source = next((s for s in result.spec.sources if s.source_key == histogram.source_key), None)
        units = {"Unit": value_unit_label(source.semantics) if source else "Image value"}
        if histogram.status != "ok":
            rows.append({**_row_identity(result, histogram.source_key, histogram.region_key, histogram.scope_id), **units,
                         "bin_index_0": None, "lower": None, "upper": None, "upper_inclusive": False,
                         "count": None, "fraction": None, "density": None, "cumulative_count": None, "cumulative_fraction": None,
                         "finite_count": histogram.finite_count, "underflow_count": histogram.underflow_count,
                         "overflow_count": histogram.overflow_count, "status": histogram.status,
                         "reason": histogram.reason or ""})
            continue
        cumulative_counts = histogram.cumulative_counts
        cumulative_fractions = histogram.cumulative_fractions
        for index, count in enumerate(histogram.counts):
            rows.append({**_row_identity(result, histogram.source_key, histogram.region_key, histogram.scope_id), **units,
                         "bin_index_0": index, "lower": histogram.edges[index],
                         "upper": histogram.edges[index+1], "upper_inclusive": index == len(histogram.counts)-1,
                         "count": count, "fraction": histogram.fractions[index],
                         "cumulative_count": cumulative_counts[index], "cumulative_fraction": cumulative_fractions[index],
                         "density": histogram.densities[index], "finite_count": histogram.finite_count,
                         "underflow_count": histogram.underflow_count, "overflow_count": histogram.overflow_count,
                         "status": histogram.status, "reason": ""})
    return rows


def _tables(result, export_payload):
    results = _result_rows(result)
    tables = {
        "Summary": _result_rows(result, summary=True) or results,
        "Results": results,
        "Sources": _source_rows(result),
        "Provenance": _provenance_rows(result, export_payload),
        "Data Dictionary": _dictionary_rows(),
    }
    if result.histograms:
        tables["Histograms"] = _histogram_rows(result)
    return tables


def _text(value):
    result = str(value)
    if _CONTROL.search(result):
        raise ValueError("unsupported_control_character")
    return result


def _csv_bytes(rows):
    headers = tuple(rows[0]) if rows else ()
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        values = []
        for key in headers:
            value = row[key]
            if value is None:
                values.append("")
            elif type(value) is bool:
                values.append("1" if value else "0")
            elif type(value) in (int, float):
                if type(value) is float and not math.isfinite(value):
                    raise ValueError("nonfinite_export_value")
                values.append(repr(value))
            else:
                values.append("'" + _text(value))
        writer.writerow(values)
    return output.getvalue().encode("utf-8")


def _atomic_target(path, overwrite):
    target = Path(path)
    if target.exists() and not overwrite:
        raise FileExistsError(str(target))
    if not target.parent.is_dir():
        raise FileNotFoundError(str(target.parent))
    handle = tempfile.NamedTemporaryFile(prefix=target.name+".", suffix=".tmp", dir=target.parent, delete=False)
    handle.close()
    return target, Path(handle.name)


def _publish(temp, target, overwrite):
    if target.exists() and not overwrite:
        raise FileExistsError(str(target))
    os.replace(temp, target)


def _sync_file(path):
    # Windows' _commit (used by os.fsync) requires a write-capable descriptor.
    # The staged file is complete and closed before this durability flush.
    with path.open("rb+") as stream:
        os.fsync(stream.fileno())


def _record(result, target, format_, export_payload):
    raw = target.read_bytes()
    return ExportRecord(export_payload["export_id"], export_payload["exported_at"], format_, str(target),
                        len(raw), sha256(raw).hexdigest(), result.result_digest, export_payload['profile_id'],
                        export_payload['profile_version'], export_payload["freshness_at_export"],
                        export_payload["exported_by_user_id"])


def _export_payload(result, user, freshness):
    if not isinstance(result, AnalysisResult) or not isinstance(user, UserIdentity):
        raise ValueError("invalid_export_context")
    if freshness not in ("current", "stale", "unverified"):
        raise ValueError("invalid_export_freshness")
    return {"schema_version": SCHEMA_VERSION, "export_id": "export:"+uuid4().hex,
            "exported_at": utc_now_iso(), "run_id": result.run_id,
            "result_digest": result.result_digest, "profile_id": PROFILE_ID,
            "profile_version": PROFILE_VERSION, "identity_policy": "recorded_series_segmentation_label_names",
            "freshness_at_export": freshness, "exported_by_user_id": user.user_id}


def export_csv_package(result, path, user, *, freshness="current", overwrite=False, cancel=None):
    export_payload = _export_payload(result, user, freshness)
    tables = _tables(result, export_payload)
    filenames = {"Cases": "cases.csv", "Summary": "summary.csv", "Results": "results_long.csv", "Sources": "sources.csv",
                 "Provenance": "provenance.csv", "Data Dictionary": "dictionary.csv",
                 "Histograms": "histograms.csv"}
    payloads = {filenames[name]: _csv_bytes(rows) for name, rows in tables.items()}
    payloads["analysis.json"] = canonical_bytes(_analysis_payload(result))
    inventory = [{"path": name, "bytes": len(data), "sha256": sha256(data).hexdigest()}
                 for name, data in sorted(payloads.items())]
    manifest = dict(export_payload, run_ids=(result.run_id,), result_digests=(result.result_digest,),
                    text_encoding=TEXT_ENCODING, selected_tables=tuple(tables),
                    selected_metric_keys=tuple((item.metric_id, item.method_version) for item in result.spec.metrics),
                    files=tuple(inventory))
    payloads["manifest.json"] = canonical_bytes(manifest)
    target, temp = _atomic_target(path, overwrite)
    try:
        _check(cancel)
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, data in sorted(payloads.items()):
                _check(cancel)
                archive.writestr(name, data)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(payloads):
                raise ValueError("invalid_csv_package")
        _sync_file(temp)
        _check(cancel)
        _publish(temp, target, overwrite)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return _record(result, target, "csv_zip", export_payload)


def _write_workbook(path, tables, cancel):
    try:
        import xlsxwriter
    except ImportError as error:
        raise RuntimeError("XlsxWriter is required for Excel export") from error
    workbook = xlsxwriter.Workbook(str(path), {"constant_memory": True, "strings_to_formulas": False,
                                               "strings_to_urls": False, "strings_to_numbers": False})
    header = workbook.add_format({"bold": True, "font_color": "white", "bg_color": "#1F4E78",
                                  "border": 1, "text_wrap": True})
    number = workbook.add_format({"num_format": "0.##############"})
    try:
        for name, rows in tables.items():
            _check(cancel)
            headers = tuple(rows[0]) if rows else ()
            if len(rows) > 1_048_575 or len(headers) > 16_384:
                raise ValueError("xlsx_sheet_limit")
            worksheet = workbook.add_worksheet(name[:31])
            worksheet.freeze_panes(1, 2 if headers[:2] == ('Region', 'Component') else 0)
            for column, key in enumerate(headers):
                worksheet.write_string(0, column, _text(key), header)
            for row_number, row in enumerate(rows, 1):
                _check(cancel)
                for column, key in enumerate(headers):
                    value = row[key]
                    if value is None:
                        worksheet.write_blank(row_number, column, None)
                    elif type(value) is bool:
                        worksheet.write_boolean(row_number, column, value)
                    elif type(value) in (int, float) and not (type(value) is int and abs(value) > 999_999_999_999_999):
                        if type(value) is float and not math.isfinite(value):
                            raise ValueError("nonfinite_export_value")
                        worksheet.write_number(row_number, column, value, number)
                    else:
                        text = _text(value)
                        if len(text) > 32767:
                            raise ValueError("xlsx_cell_limit")
                        worksheet.write_string(row_number, column, text)
            if headers:
                worksheet.autofilter(0, 0, len(rows), len(headers)-1)
                worksheet.set_column(0, len(headers)-1, 18)
        workbook.close()
    except Exception:
        try:
            workbook.close()
        except Exception:
            pass
        raise


def export_xlsx(result, path, user, *, freshness="current", overwrite=False, cancel=None):
    export_payload = _export_payload(result, user, freshness)
    tables = _tables(result, export_payload)
    target, temp = _atomic_target(path, overwrite)
    try:
        _check(cancel)
        _write_workbook(temp, tables, cancel)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() is not None or "xl/workbook.xml" not in archive.namelist():
                raise ValueError("invalid_xlsx")
        _sync_file(temp)
        _check(cancel)
        _publish(temp, target, overwrite)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return _record(result, target, "xlsx", export_payload)


def export_collection(results, path, user, format_, *, freshness, overwrite=False, cancel=None, case_context=None,
                      wide=False, column_orders=None, histogram_views=None, profile=None, before_publish=None):
    """One atomic file, original run IDs/digests and a per-run export event."""
    from dataclasses import replace
    from .runs import retained_bytes
    if (type(results) is not tuple or not (0 if case_context else 1) <= len(results) <= 128
            or len({r.run_id for r in results}) != len(results) or len(freshness) != len(results)
            or sum(len(r.metrics) for r in results) > 100000 or retained_bytes(results) > 64*1024**2):
        raise ValueError("Select distinct results within the 100,000-measure / 64 MiB export limit")
    if format_ not in ("xlsx", "csv_zip"):
        raise ValueError("Unsupported statistics export format")
    if wide and case_context is not None:
        raise ValueError('Wide Results export is separate from cohort export')
    if profile is not None:
        from .export_profile import StatisticsExportProfile
        if type(profile) is not StatisticsExportProfile or wide:
            raise ValueError("Invalid statistics collection profile")
        profile.validate_results(results)
    cases = () if case_context is None else case_context
    if (type(cases) is not tuple or len(cases)>128 or any(type(c) is not dict for c in cases)
            or len({c.get('case_id') for c in cases})!=len(cases)):
        raise ValueError('Invalid batch case export context')
    context = {c['run_id']: c for c in cases if c.get('status')=='succeeded'}
    if cases and set(context)!={r.run_id for r in results}:
        raise ValueError('Case results do not match the cohort export')
    if not isinstance(user,UserIdentity):raise ValueError('Statistics export requires an authenticated user')
    payloads = [_export_payload(r, user, state) for r, state in zip(results, freshness)]
    for payload in payloads:
        payload['export_id'] = payloads[0]['export_id']
        payload['exported_at'] = payloads[0]['exported_at']
        if profile is not None:
            payload.update(profile_id='configured_batch_statistics', profile_version='1',
                export_selection=profile.record(), identity_policy='selected_display_names' if profile.include_names else 'omit_display_names_provenance_ids_retained')
        if wide:
            payload.update(profile_id='named_statistics_wide', profile_version='2')
    tables = {}
    if cases:
        tables['Cases']=[{'Case': c['case_name'], 'Patient / group': c['patient_id'], 'Case ID': c['case_id'],
            'Checkpoint ID': c['checkpoint_file_id'], 'Checkpoint SHA256': c['checkpoint_sha256'],
            'Status': c['status'], 'Reason': c['reason'], 'Run ID': c['run_id'], 'Result digest': c['result_digest']} for c in cases]
    for result, payload in (() if wide else zip(results, payloads)):
        _check(cancel)
        if profile is None:
            result_tables = _tables(result, payload)
        else:
            from .export_profile import result_tables as configured_tables
            result_tables = configured_tables(result, payload, profile)
        for name, rows in result_tables.items():
            if name == "Data Dictionary" and name in tables:
                continue
            if cases and name!='Data Dictionary':
                case=context[result.run_id]
                prefix={'Case':case['case_name'],'Patient / group':case['patient_id'],'Case ID':case['case_id'],
                        'Checkpoint SHA256':case['checkpoint_sha256'],'Run ID':result.run_id}
                rows=[{**prefix,**row} for row in rows]
            tables.setdefault(name, []).extend(rows)
    if profile is not None:
        from .export_profile import project_rows
        tables = {name: project_rows(rows, profile) for name, rows in tables.items()}
        tables['Export settings'] = [{'Profile': 'configured_batch_statistics', 'Version': '1',
            'Settings JSON': canonical_bytes(profile.record()).decode('utf-8'),
            'Policy': 'Saved results only; no recalculation. Omitted display names do not remove all identifiers. Empty optional tables are omitted.'}]
    if wide:
        tables = _wide_tables(results, payloads, column_orders or {}, cancel, histogram_views)
    target, temp = _atomic_target(path, overwrite)
    try:
        _check(cancel)
        if format_ == "xlsx":
            _write_workbook(temp, tables, cancel)
        else:
            filenames = {"Cases": "cases.csv", "Summary": "summary.csv", "Results": "results_long.csv", "Sources": "sources.csv",
                         "Provenance": "provenance.csv", "Data Dictionary": "dictionary.csv", "Histograms": "histograms.csv", "Per-slice": "per_slice.csv", "Export settings": "export_settings.csv"}
            files = {(name + '.csv' if wide else filenames[name]): _csv_bytes(rows) for name, rows in tables.items()}
            from .export_profile import analysis_payload
            files['analyses.json'] = canonical_bytes(tuple(analysis_payload(r, profile) if profile else _analysis_payload(r) for r in results))
            manifest = dict(schema_version=SCHEMA_VERSION, export_id=payloads[0]['export_id'] if payloads else str(uuid4()),
                run_ids=tuple(r.run_id for r in results), result_digests=tuple(r.result_digest for r in results),
                exports=payloads, text_encoding=TEXT_ENCODING, selected_tables=tuple(tables),
                export_selection=profile.record() if profile else None,
                files=tuple(dict(path=name, bytes=len(data), sha256=sha256(data).hexdigest()) for name, data in files.items()))
            files['manifest.json'] = canonical_bytes(manifest)
            with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for name, data in files.items():
                    _check(cancel)
                    archive.writestr(name, data)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise ValueError("Invalid statistics collection file")
        _sync_file(temp)
        _check(cancel)
        if before_publish is not None:
            before_publish()
        _publish(temp, target, overwrite)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    if not results:return ()
    first = _record(results[0], target, format_, payloads[0])
    return tuple(replace(first, result_digest=result.result_digest, freshness_at_export=state)
                 for result, state in zip(results, freshness))


def export_comparison_collection(results, cases, freshness, path, user, format_, *,
                                 overwrite=False, cancel=None, before_publish=None, cohort=None):
    """Export immutable Batch comparison evidence through the Statistics writer."""
    from piriview.quantification.comparison import ComparisonResult
    from piriview.quantification.runs import retained_bytes
    from piriview.core.provenance import utc_now_iso
    if (format_ not in ('csv_zip','xlsx') or type(results) is not tuple or
            type(cases) is not tuple or type(freshness) is not tuple or
            len(results) != len(freshness) or len(results)>128 or len(cases)>128 or
            any(not isinstance(r,ComparisonResult) for r in results) or
            any(v not in ('unverified','stale','current') for v in freshness) or
            retained_bytes(results)>64*1024**2 or not isinstance(user,UserIdentity)):
        raise ValueError('Invalid comparison export selection')
    if cohort is not None:
        from .comparison_cohort import validate_snapshot
        cohort_plan,retained=validate_snapshot(cohort)
        if (tuple(r.result_digest for r in retained)!=tuple(r.result_digest for r in results)
                or canonical_bytes(cohort['cases'])!=canonical_bytes(cases)):
            raise ValueError('Export differs from retained cohort')
    by_run={r.run_id:r for r in results}
    if len(by_run)!=len(results) or {c['run_id'] for c in cases
            if c['run_id']}!=set(by_run):
        raise ValueError('Comparison results do not match selected cases')
    export_id='export:'+uuid4().hex
    exported_at=utc_now_iso()
    tables={'Cases':[], 'Results':[], 'Provenance':[]}
    for row in cases:
        _check(cancel)
        tables['Cases'].append({'Case':row['case_name'],'Case ID':row['case_id'],
            'Checkpoint SHA256':row['checkpoint_sha256'],'Status':row['status'],
            'Reason':row['reason'],'Run ID':row['run_id'],'Result digest':row['result_digest'],
            'Freshness':dict(zip((r.run_id for r in results),freshness)).get(row['run_id'],'unverified')})
        result=by_run.get(row['run_id'])
        if result is None:continue
        for pair in result.pairs:
            for metric in pair.metrics:
                if cohort is not None and metric.metric_id not in cohort_plan.cohort_options.metric_ids:continue
                tables['Results'].append({'Case':row['case_name'],'Case ID':row['case_id'],
                    'Run ID':result.run_id,'Checkpoint SHA256':result.checkpoint_sha256,
                    'Reference segmentation':result.reference.name,'Comparison segmentation':result.comparison.name,
                    'Reference segmentation ID':result.reference.segmentation_id,
                    'Comparison segmentation ID':result.comparison.segmentation_id,
                    'Reference label':pair.pair.reference_name,'Reference value':pair.pair.reference_value,
                    'Comparison label':pair.pair.comparison_name,'Comparison value':pair.pair.comparison_value,
                    'Pair status':pair.status,'Surface tolerance mm':pair.surface_tolerance_mm,
                    'Metric':metric.metric_id,'Method version':metric.method_version,
                    'Value':metric.value,'Unit':metric.unit,'Status':metric.status,'Reason':metric.reason})
        tables['Provenance'].append({'Case ID':row['case_id'],'Run ID':result.run_id,
            'Checkpoint SHA256':result.checkpoint_sha256,
            'Reference segmentation ID':result.reference.segmentation_id,
            'Reference content SHA256':result.reference.content_sha256,
            'Reference revision':result.reference.revision,
            'Comparison segmentation ID':result.comparison.segmentation_id,
            'Comparison content SHA256':result.comparison.content_sha256,
            'Comparison revision':result.comparison.revision,
            'Grid shape':str(result.reference.grid.shape_zyx),
            'Grid affine LPS':str(result.reference.grid.affine_xyz_to_lps_mm),
            'Comparison original grid shape':str(result.comparison.grid.shape_zyx),
            'Comparison original grid affine LPS':str(result.comparison.grid.affine_xyz_to_lps_mm),
            'Comparison lattice':result.geometry.comparison_lattice if result.geometry else 'same_native_grid',
            'Sampling policy':result.geometry.sampling_policy if result.geometry else 'native_exact',
            'Mapping ID':result.geometry.mapping_id if result.geometry else '',
            'Mapping version':result.geometry.mapping_version if result.geometry else '',
            'Mapping evidence':canonical_bytes(asdict(result.geometry)).decode() if result.geometry else '',
            'Surface method':result.geometry.surface_method if result.geometry else '',
            'Run surface tolerance mm':result.surface_tolerance_mm,
            'Suggestion method':result.suggestion_version,'Software version':result.software_version,
            'Started at':result.started_at,'Finished at':result.finished_at,
            'Analysis user ID':result.analysis_user.user_id,'Result digest':result.result_digest})
    if any(r.schema_version=='comparison:2' for r in results):
        from .registry import resolve
        requested=dict.fromkeys((m.metric_id,m.method_version) for r in results for m in r.metrics)
        tables['Dictionary']=[asdict(resolve(*key)) for key in requested]
    if cohort is not None:
        tables['Cohort Summary']=[{**row,'reasons':canonical_bytes(row['reasons']).decode(),
            'failure_reasons':canonical_bytes(row['failure_reasons']).decode()} for row in cohort['summaries']]
        selections={s.case_id:s for s in cohort_plan.case_selections}
        tables['Label Mapping']=[]
        for mapping in cohort_plan.cohort_options.mappings:
            selection=selections[mapping.case_id]
            pair=next(p for p in selection.pairs if (p.reference_value,p.comparison_value)==
                      (mapping.reference_value,mapping.comparison_value))
            tables['Label Mapping'].append({'Case ID':mapping.case_id,'Group':mapping.group,
                'Reference segmentation ID':selection.reference_id,'Comparison segmentation ID':selection.comparison_id,
                'Reference label':pair.reference_name,'Reference value':pair.reference_value,
                'Comparison label':pair.comparison_name,'Comparison value':pair.comparison_value,
                'Mapping origin':mapping.origin,'Suggestion method':cohort_plan.suggestion_version,
                'Tolerance override mm':pair.tolerance_mm,
                'Effective tolerance mm':pair.tolerance_mm if pair.tolerance_mm is not None else cohort_plan.surface_tolerance_mm})
        # Ordered chunks preserve complete evidence even past Excel's cell length limit.
        frozen=canonical_bytes(cohort).decode()
        chunks=[frozen[i:i+15000] for i in range(0,len(frozen),15000)]
        tables['Frozen Configuration']=[{'Snapshot digest':cohort['snapshot_digest'],
            'Part':i,'Parts':len(chunks),'Payload JSON':part} for i,part in enumerate(chunks,1)]
        tables['Aggregation Dictionary']=[{'Policy':cohort_plan.cohort_options.policy,
            'Definition':'Equal eligible case weight; sample SD (n-1), unavailable for n<2. Macro Dice/IoU exclude both-empty. Micro sums eligible TP/FP/FN including both-empty; no eligible cases is unavailable. Surface Dice groups exact recorded tolerance. Groups are explicitly reviewed; one pair per case/group.',
            'Empty policy':cohort_plan.cohort_options.empty_policy,
            'Metric selection':'Selected metrics are reported; the frozen physical result also retains supporting overlap and surface metrics.'}]
    target,temp=_atomic_target(path,overwrite)
    try:
        _check(cancel)
        if format_=='xlsx':
            _write_workbook(temp,tables,cancel)
        else:
            payloads={name.lower()+'.csv':_csv_bytes(rows) for name,rows in tables.items()}
            payloads['analyses.json']=canonical_bytes(tuple(r.to_dict() for r in results))
            if cohort is not None:payloads['cohort.json']=canonical_bytes(cohort)
            manifest={'schema_version':'comparison_cohort:1' if cohort is not None else 'comparison:2' if any(r.schema_version=='comparison:2' for r in results) else 'comparison:1','export_id':export_id,
                'run_ids':tuple(r.run_id for r in results),
                'result_digests':tuple(r.result_digest for r in results),
                'freshness':freshness,'files':tuple({'path':name,'bytes':len(data),
                    'sha256':sha256(data).hexdigest()} for name,data in payloads.items())}
            payloads['manifest.json']=canonical_bytes(manifest)
            with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
                for name,data in payloads.items():
                    _check(cancel);archive.writestr(name,data)
            with zipfile.ZipFile(temp) as archive:
                if archive.testzip() is not None:raise ValueError('Invalid comparison export')
        _sync_file(temp)
        _check(cancel)
        if before_publish is not None:before_publish()
        _check(cancel)
        _publish(temp,target,overwrite)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return tuple(ExportRecord(export_id,exported_at,format_,str(target),
        target.stat().st_size,sha256(target.read_bytes()).hexdigest(),r.result_digest,
        'batch_segmentation_comparison','2' if r.schema_version=='comparison:2' else '1',state,user.user_id)
        for r,state in zip(results,freshness))


def _wide_tables(results, payloads, column_orders, cancel, histogram_views=None):
    """Results profile: summary, one primary table per run, structured evidence."""
    from .presentation import result_table, row_histogram, tab_name
    tables = {'Summary': []}
    evidence = {'Sources': [], 'Provenance': [], 'Histograms': [], 'Displayed Histograms': []}
    from .histogram_view import present_histogram, HistogramViewSettings
    histogram_views = histogram_views or {}
    contexts = {(r.run_id, *key) for r in results for key in r.spec.bindings}
    if any(key not in contexts or type(value) is not HistogramViewSettings for key, value in histogram_views.items()):
        raise ValueError('Histogram views must refer to selected immutable result rows')
    used = {name.casefold() for name in (*tables, *evidence, 'Data Dictionary', 'History')}
    for index, (result, payload) in enumerate(zip(results, payloads), 1):
        _check(cancel)
        title = re.sub(r'[\[\]*?/\\:\x00-\x1f]', '_', tab_name(result)).strip(" '")
        base = f'R{index:03d} {title}'[:31].rstrip(" '")
        name, suffix = base, 1
        while name.casefold() in used:
            suffix += 1
            name = base[:26] + f' {suffix}'
        used.add(name.casefold())
        table = result_table(result)
        tables['Summary'].append({
            'Result table': name, 'Run ID': result.run_id, 'Result digest': result.result_digest,
            'Sources': ' · '.join(dict(result.source_metadata).values()),
            'Regions': ' · '.join(region_names(result, r.region_key)[1] for r in result.spec.regions),
            'Region count': len(result.spec.regions),
            'Region types': ' · '.join(dict.fromkeys(r.owner_kind for r in result.spec.regions)),
            'Extent': ' · '.join(scope_name(s) for s in result.spec.scopes),
            'Rows': len(table.rows), 'Metrics': len(result.spec.metrics),
            'Calculated at (UTC)': calculation_time(result.finished_at),
            'Calculated by': result.analysis_user.display_name, 'Status': payload['freshness_at_export'],
        })
        tables[name] = table.records(column_orders.get(result.run_id))
        evidence['Sources'].extend({'Run ID': result.run_id, **row} for row in _source_rows(result))
        for row in _provenance_rows(result, payload):
            # Excel limits each cell to 32,767 characters. Preserve complete
            # large multi-region/bin records in explicitly ordered parts.
            text = row['payload_json']
            chunks = tuple(text[i:i+15000] for i in range(0, len(text), 15000))
            evidence['Provenance'].extend({**row, 'payload_json': chunk, 'part': part, 'parts': len(chunks)}
                                          for part, chunk in enumerate(chunks, 1))
        # Match the visible quantitative axis using only this run's recorded factor.
        from dataclasses import replace
        for histogram in result.histograms:
            transformed, unit = row_histogram(result, (histogram.source_key, histogram.region_key, histogram.scope_id))
            rows = _histogram_rows(replace(result, histograms=(transformed,)))
            evidence['Histograms'].extend({'Run ID': result.run_id, 'Configuration': 'Recorded/default', **row, 'Unit': unit} for row in rows)
            key = (histogram.source_key, histogram.region_key, histogram.scope_id)
            view = present_histogram(result, key, histogram_views.get((result.run_id, *key)))
            h, settings = view.histogram, view.settings
            view_rows = _histogram_rows(replace(result, histograms=(h,)))
            low, high = settings.range or ((h.edges[0], h.edges[-1]) if h.edges else (None, None))
            for bin_index, row in enumerate(view_rows):
                evidence['Displayed Histograms'].append({'Run ID': result.run_id, 'Source key': key[0],
                    'Region key': key[1], 'Scope ID': key[2], 'Configuration': 'Current view', 'Unit': view.unit,
                    'Bin count': len(h.counts), 'Binning': 'Auto' if settings.bins == 0 else 'Merged recorded bins',
                    'Range mode': 'Custom viewport' if settings.range else 'Full recorded range',
                    'View minimum': low, 'View maximum': high, 'Normalization': settings.normalization,
                    'Cumulative': settings.cumulative, 'Vertical axis': view.y_label,
                    'Displayed value': view.values[bin_index] if bin_index < len(view.values) else None,
                    'Summary markers': ' · '.join(f'{label}: {value!r}' for label, value in view.markers), **row, 'Unit': view.unit})
    tables.update({name: rows for name, rows in evidence.items() if rows})
    tables['Data Dictionary'] = _dictionary_rows() + [
        dict(field_id=key, metric_id='', method_version='', label=key, definition=definition,
             value_type='text', unit_rule='', missing_policy='') for key, definition in (
            ('Region / Component', 'One row per recorded region, source and extent; units are in metric headers. Blank cells are unavailable; reasons remain in Provenance.'),
            ('Histogram Unit', 'Bin edges and densities use the recorded quantitative scale. SUVbw edges multiply original values by the recorded factor; densities divide by it. Counts and fractions are unchanged.'),
            ('Provenance part / parts', 'For each run_id, record_kind and record_key, concatenate payload_json in ascending part order to recover the complete canonical JSON record.'),
            ('Displayed Histograms', 'Current per-row view. Bins combine adjacent recorded bins exactly; range is viewport only. Fractions/percent use all finite samples, including recorded underflow/overflow. Scalar metrics and original histograms are unchanged.'),
        )]
    return tables
