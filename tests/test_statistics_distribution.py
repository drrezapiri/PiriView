"""Independent small-data oracles and collection/reuse regressions for STAT-08."""
from dataclasses import replace
from fractions import Fraction
import csv
import io
import json
import math
import zipfile
import numpy as np
import pytest

from piriview.quantification.models import Grid, Limits, MetricRequest, VolumeInputs, VolumeSpec
from piriview.quantification.engine import calculate
from piriview.quantification.registry import DISTRIBUTION_METRICS, HISTOGRAM_METRICS
from piriview.quantification.runs import HistogramSpec, Scope
from piriview.quantification.history import result_groups, verify_archive
from piriview.quantification.histogram import calculate_histogram
from piriview.app.statistics import apply_preset
from piriview.project.statistics import encode_archive, decode_archive
from test_statistics_service import service, request, drain, USER


def numerical(values, **options):
    values = np.array(values, dtype=float).reshape(1, 1, -1)
    grid = Grid(values.shape, tuple(float(v) for v in np.eye(4).flat))
    spec = VolumeSpec('r', 1, 's', metrics=tuple(MetricRequest(k) for k in DISTRIBUTION_METRICS if k not in HISTOGRAM_METRICS))
    return calculate(spec, VolumeInputs(np.ones_like(values, dtype=np.uint8), grid, values, grid, 's'), **options)


@pytest.mark.parametrize('values', [(0,1,2,3), (1,1,2,8,12), (1000001,1000001,1000002,1000008,1000012)])
def test_distribution_against_rational_population_moments(values):
    result = numerical(values)
    mean = sum(Fraction(v) for v in values)/len(values)
    m2 = sum((Fraction(v)-mean)**2 for v in values)/len(values)
    m3 = sum((Fraction(v)-mean)**3 for v in values)/len(values)
    m4 = sum((Fraction(v)-mean)**4 for v in values)/len(values)
    assert result.metric('skewness').value == pytest.approx(float(m3)/float(m2)**1.5)
    assert result.metric('kurtosis_excess').value == pytest.approx(float(m4/m2**2)-3)
    ordered = sorted(values)
    def quantile(p):
        pos = (len(ordered)-1)*p
        lo = int(pos)
        return ordered[lo]+(pos-lo)*(ordered[min(lo+1,len(ordered)-1)]-ordered[lo])
    for metric, p in [('p01',.01),('p10',.1),('p90',.9),('p99',.99)]:
        assert result.metric(metric).value == pytest.approx(quantile(p))
    deviations = sorted(abs(v-quantile(.5)) for v in values)
    n=len(deviations)
    assert result.metric('mad').value == pytest.approx((deviations[(n-1)//2]+deviations[n//2])/2)


@pytest.mark.parametrize('values', [(7,), (7,7,7), (7,7,float('nan'),float('inf'))])
def test_constant_distribution_and_finite_sample_policy(values):
    result=numerical(values)
    for key in ('skewness','kurtosis_excess'):
        assert result.metric(key).reason == 'constant_distribution'
    assert result.metric('mad').value == 0
    assert result.metric('p99').value == 7


def test_quantile_memory_limit_does_not_disable_streamed_shape_metrics():
    result=numerical([1,2,3,7], limits=Limits(max_quantile_samples=2))
    assert result.metric('mad').reason == 'resource_limit'
    assert result.metric('p99').reason == 'resource_limit'
    assert result.metric('skewness').status == 'ok'


def completed(service, bindings=None):
    run = service.submit(bindings or request(), USER)
    drain(service)
    assert service.status(run).state == 'succeeded', service.status(run)
    return service.result(run)


def extended(bindings=None, **kwargs):
    return apply_preset(bindings or request(), False, include_distribution=True, **kwargs)


def test_shared_bins_entropy_uniformity_and_cdf_round_trip(service):
    owner=service.inputs.segmentation.get('seg')
    from piriview.segmentation.models import SegmentLabel
    values=owner.values.copy(); values[1]=2
    service.inputs.segmentation.commit((replace(owner, values=values, labels=(*owner.labels, SegmentLabel(2,'Second',(0,255,0)))),), replace_workspace=True)
    bindings=extended((request()[0], request(2, 'r2')[0]), histogram_bins=2, histogram_normalization='cumulative')
    result=completed(service, bindings)
    a,b=result.histograms
    assert a.edges == b.edges == (0.,5.5,11.)
    assert a.counts == (6,0) and b.counts == (0,6)
    assert a.cumulative_fractions == (1.,1.) and b.cumulative_fractions == (0.,1.)
    for m in result.metrics:
        if m.metric_id == 'histogram_entropy': assert m.value == 0
        if m.metric_id == 'histogram_uniformity': assert m.value == 1
    assert decode_archive(json.loads(json.dumps(encode_archive(service.archive)))) == service.archive
    assert verify_archive(service.archive, service.inputs) == ((result.run_id,'current'),)


def test_fixed_bins_include_outside_categories_in_entropy_and_cdf(service):
    bindings=extended()
    bindings=(replace(bindings[0], histogram=HistogramSpec('fixed_edges',(3.,6.,9.),2)),)
    result=completed(service, bindings)
    h=result.histograms[0]
    assert h.counts == (3,4) and h.underflow_count == 3 and h.overflow_count == 2
    probabilities=[3/12,4/12,3/12,2/12]
    metrics={m.metric_id:m for m in result.metrics}
    assert metrics['histogram_entropy'].value == pytest.approx(-sum(p*math.log2(p) for p in probabilities))
    assert metrics['histogram_uniformity'].value == pytest.approx(sum(p*p for p in probabilities))
    assert h.cumulative_counts == (6,10)
    assert h.cumulative_fractions[-1] == 10/12


def test_automatic_collection_reuse_and_weak_storage_lifetime(service, monkeypatch):
    result=completed(service)
    assert service.archive.records[0].result is result
    old_revision=service.archive_revision
    service.detach_selection(10)
    service.inputs.segmentation.update_label(('seg',1), name='Renamed', color=(0,255,0))
    assert service.freshness(result.run_id) == 'current'
    def forbidden(*a,**k): raise AssertionError('Must not compute unchanged values')
    service.compute=forbidden
    assert service.matching_result(request()) is result
    assert service.submit(request(), USER, selection_generation=11) == result.run_id
    assert service.archive_revision == old_revision
    assert not service.busy
    # Equivalent bytes adopted in a different owner buffer are verified off-thread.
    owner=service.inputs.segmentation.get('seg')
    service.inputs.segmentation.commit((replace(owner, values=owner.values.copy()),), replace_workspace=True)
    checked=completed(service)
    assert checked is result
    assert service.freshness(result.run_id) == 'current'
    assert len(service.archive.records)==1


def test_replacement_versions_and_scope_settings_distinction(service):
    first=completed(service)
    owner=service.inputs.segmentation.get('seg')
    values=owner.values.copy(); values[0,0,0]=0
    service.inputs.segmentation.commit((replace(owner, values=values),), replace_workspace=True)
    assert service.freshness(first.run_id)=='stale'
    second=completed(service)
    assert len(service.archive.records)==1 and second.run_id!=first.run_id
    service.set_keep_previous_versions(True)
    values[0,0,1]=0
    service.inputs.segmentation.commit((replace(owner, values=values),), replace_workspace=True)
    third=completed(service)
    groups=result_groups(service.archive)
    assert [[e.result.run_id for e in g] for g in groups]==[[third.run_id,second.run_id]]
    fourth=completed(service, extended())
    assert len(result_groups(service.archive))==2
    assert fourth.run_id not in (first.run_id,second.run_id,third.run_id)


def test_reopen_reuses_result_without_worker_or_new_analysis_identity(service, monkeypatch):
    result=completed(service,extended())
    restored=decode_archive(json.loads(json.dumps(encode_archive(service.archive))))
    service.restore_archive(restored, verify_archive(restored,service.inputs))
    monkeypatch.setattr(service._executor, 'submit', lambda *a,**k: pytest.fail('No worker required after verified reopen'))
    assert service.submit(extended(),USER)==result.run_id
    assert service.result(result.run_id)==result


@pytest.mark.parametrize('format_', ['csv_zip','xlsx'])
def test_collection_export_preserves_multiple_runs_and_full_precision(service,tmp_path,format_):
    from piriview.quantification.exporting import export_collection
    first=completed(service,extended(histogram_bins=4))
    second=completed(service,request(source=False))
    path=tmp_path/('collection.zip' if format_=='csv_zip' else 'collection.xlsx')
    records=export_collection((first,second),path,USER,format_,freshness=('current','current'))
    assert [r.result_digest for r in records]==[first.result_digest,second.result_digest]
    assert records[0].sha256==records[1].sha256
    if format_=='csv_zip':
        with zipfile.ZipFile(path) as z:
            manifest=json.loads(z.read('manifest.json'))
            assert manifest['run_ids']==[first.run_id,second.run_id]
            rows=list(csv.DictReader(io.StringIO(z.read('results_long.csv').decode('utf-8-sig'))))
            # Research-safe text cells retain the existing explicit apostrophe encoding.
            assert len(rows)==len(first.metrics)+len(second.metrics)
            provenance=list(csv.DictReader(io.StringIO(z.read("provenance.csv").decode())))
            assert {row["run_id"].lstrip("'") for row in provenance}=={first.run_id,second.run_id}
            hs=list(csv.DictReader(io.StringIO(z.read('histograms.csv').decode('utf-8-sig'))))
            assert float(hs[-1]['cumulative_fraction'])==1
    else:
        from xml.etree import ElementTree as ET
        with zipfile.ZipFile(path) as z:
            sheet=ET.fromstring(z.read('xl/worksheets/sheet2.xml'))
            ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            rows=sheet.findall('s:sheetData/s:row',ns)[1:]
            assert len(rows)==len(first.metrics)+len(second.metrics)
            provenance=z.read('xl/worksheets/sheet4.xml').decode()
            assert first.run_id in provenance and second.run_id in provenance



def test_format26_preserves_legacy_results_and_presets(service):
    from piriview.project.codec import to_manifest
    from piriview.project.model import ProjectDocument
    from piriview.project.migrations import migrate_project_dict
    result=completed(service)
    service.save_preset('Old','volume','z',0,0,False,USER)
    payload=json.loads(json.dumps(to_manifest(ProjectDocument(analyses=service.archive))))
    payload['project_format_version']=26
    archive=payload['analyses']; archive['schema_version']='1.0'; archive.pop('keep_previous_versions')
    for preset in archive['presets']:
        for key in ('include_distribution','histogram_bins','histogram_normalization'):preset.pop(key)
    restored=decode_archive(migrate_project_dict(payload)['analyses'])
    assert restored.records[0].result==result
    assert restored.presets[0].include_distribution is False
    assert not restored.keep_previous_versions


def test_wider_changed_mask_encoding_recalculates_instead_of_failing_reuse(service):
    result=completed(service)
    owner=service.inputs.segmentation.get('seg')
    values=owner.values.astype(np.int64); values[0,0,0]=1000
    service.inputs.segmentation.commit((replace(owner,values=values),),replace_workspace=True)
    next_result=completed(service)
    assert next_result.run_id!=result.run_id
    assert next(m for m in next_result.metrics if m.metric_id=='region_count').value==11
