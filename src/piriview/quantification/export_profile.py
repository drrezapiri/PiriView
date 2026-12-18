"""Validated presentation choices over immutable statistics results."""
from dataclasses import asdict, dataclass, replace

from .registry import definitions, resolve

OPTIONAL_COLUMNS = ('Case', 'Patient / group', 'Series name', 'Segmentation name',
                    'Label name', 'Calculated at (UTC)')
TABLES = ('Summary', 'Results', 'Per-slice', 'Histograms')


@dataclass(frozen=True)
class StatisticsExportProfile:
    metric_ids: tuple[str, ...] | None = None
    tables: tuple[str, ...] = TABLES
    columns: tuple[str, ...] = OPTIONAL_COLUMNS
    include_names: bool = True
    layout: str = 'combined'
    format: str = 'xlsx'

    def __post_init__(self):
        for values, allowed in ((self.tables, TABLES), (self.columns, OPTIONAL_COLUMNS)):
            if type(values) is not tuple or len(set(values)) != len(values) or not set(values) <= set(allowed):
                raise ValueError('Invalid statistics export tables or columns')
        if not self.tables:
            raise ValueError('Select at least one statistics table')
        if self.metric_ids is not None:
            known = {d.metric_id for d in definitions()}
            if (type(self.metric_ids) is not tuple or not self.metric_ids or
                    len(set(self.metric_ids)) != len(self.metric_ids) or not set(self.metric_ids) <= known):
                raise ValueError('Choose distinct known export metrics')
        if type(self.include_names) is not bool or self.layout not in ('combined', 'per_case') or self.format not in ('xlsx', 'csv_zip'):
            raise ValueError('Invalid statistics export layout, format or names policy')

    def record(self):
        return asdict(self)

    @classmethod
    def from_record(cls, record):
        if type(record) is not dict or set(record) != set(cls.__dataclass_fields__):
            raise ValueError('Invalid statistics export preset')
        data = dict(record)
        for key in ('metric_ids', 'tables', 'columns'):
            if isinstance(data[key], list):
                data[key] = tuple(data[key])
        return cls(**data)

    def validate_results(self, results):
        available = {m.metric_id for r in results for m in r.metrics}
        missing = set(self.metric_ids or ()) - available
        if results and missing:
            raise ValueError('These metrics were not calculated in this run: ' + ', '.join(sorted(missing)) + '. Start a new calculation explicitly.')


def analysis_payload(result, profile):
    from .exporting import _analysis_payload
    payload = _analysis_payload(result)
    if profile.metric_ids is not None:
        payload['metrics'] = tuple(m for m in payload['metrics'] if m['metric_id'] in profile.metric_ids)
    if 'Histograms' not in profile.tables:
        payload['histograms'] = ()
    if not profile.include_names or 'Series name' not in profile.columns:
        payload.pop('source_names', None)
    if not profile.include_names:
        payload.pop('region_names', None)
    else:
        payload['region_names'] = tuple((key,
            segmentation if 'Segmentation name' in profile.columns else '',
            label if 'Label name' in profile.columns else '') for key, segmentation, label in payload['region_names'])
    payload['export_selection'] = profile.record()
    return payload


def project_rows(rows, profile):
    excluded = set(OPTIONAL_COLUMNS) - set(profile.columns)
    if not profile.include_names:
        excluded.update(OPTIONAL_COLUMNS[:-1])
    return [{k: v for k, v in row.items() if k not in excluded} for row in rows]


def result_tables(result, payload, profile):
    from .units import metric_unit_label
    from .exporting import (_row_identity, _unit_label, _HEADLINES, _source_rows,
                            _provenance_rows, _dictionary_rows, _histogram_rows)
    scopes = {s.scope_id: s for s in result.spec.scopes}
    rows, slices, summary = [], [], []
    for metric in result.metrics:
        if profile.metric_ids is not None and metric.metric_id not in profile.metric_ids:
            continue
        scope = scopes[metric.scope_id]
        row = {**_row_identity(result, metric.source_key, metric.region_key, metric.scope_id),
            'Source key': metric.source_key, 'Region key': metric.region_key, 'Scope ID': metric.scope_id,
            'Metric ID': metric.metric_id, 'Method version': metric.method_version,
            'Measurement': resolve(metric.metric_id, metric.method_version).label,
            'Value': metric.value, 'Unit': metric_unit_label(result, metric),
            'Status': metric.status, 'Reason': metric.reason or ''}
        rows.append(row)
        if scope.kind == 'native_slice':
            slices.append({**row, 'Native axis': scope.axis, 'Slice (1-based)': scope.indices[0]+1})
        if metric.metric_id in _HEADLINES:
            summary.append(row)
    candidates = {'Summary': summary or rows, 'Results': rows, 'Per-slice': slices}
    if 'Histograms' in profile.tables:
        from .presentation import row_histogram
        histograms = []
        for original in result.histograms:
            key = (original.source_key, original.region_key, original.scope_id)
            histogram, unit = row_histogram(result, key)
            histograms.extend({'Source key': key[0], 'Region key': key[1], 'Scope ID': key[2], **row, 'Unit': unit}
                for row in _histogram_rows(replace(result, histograms=(histogram,))))
        candidates['Histograms'] = histograms
    tables = {name: candidates[name] for name in profile.tables if candidates.get(name)}
    tables['Sources'] = [{'Source key': source.source_key, **row}
        for source, row in zip(result.spec.sources, _source_rows(result))]
    provenance = _provenance_rows(result, payload)
    for row in provenance:
        if row['record_kind'] == 'analysis':
            from .runs import canonical_bytes
            row['payload_json'] = canonical_bytes(analysis_payload(result, profile)).decode('utf-8')
    # Preserve complete records beyond Excel's cell limit using ordered parts.
    tables['Provenance'] = [{**row, 'payload_json': row['payload_json'][start:start+15000],
        'part': start//15000+1, 'parts': max(1, (len(row['payload_json'])+14999)//15000)}
        for row in provenance for start in range(0, max(1, len(row['payload_json'])), 15000)]
    tables['Data Dictionary'] = _dictionary_rows()
    return tables
