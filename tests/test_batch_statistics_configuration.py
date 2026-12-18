"""Configured batch calculations and projection of saved results, without recalc."""
from dataclasses import replace
from hashlib import sha256
import json
from threading import Event
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import pytest

from piriview.batch.statistics import StatisticsPlan, read_result, job_path
from piriview.batch.statistics_presets import save_preset, load_preset
from piriview.quantification.export_profile import StatisticsExportProfile
from piriview.quantification.exporting import ExportCancelled
from piriview.quantification.clinical import ClinicalOptions
from test_batch import setup_batch, register, activate, checkpoint
from test_segment_editing import stroke
from test_statistics_export import decoded_csv


@pytest.fixture
def batch_run(tmp_path):
    c=setup_batch(tmp_path)
    cases=[register(c,tmp_path,i) for i in (1,2)]
    for i, case in enumerate(cases):
        activate(c,case);stroke(c,[(1.,1.)]);cases[i]=checkpoint(c);c.batch.end()
    plan=StatisticsPlan(('image',),('Target A',),scope='native_stack',first=0,last=1,
        metric_ids=('mean','region_count'),automatic_metrics=False,histogram_bins=8)
    job=c.batch.create_statistics_job(tuple(case.case_id for case in cases),plan)
    record=c.batch.run_statistics_job(job)
    assert all(row['status']=='succeeded' for row in record['cases'])
    return c,job,record


def test_configured_csv_filters_and_preserves_values_scopes_ids_and_digests(batch_run,tmp_path,monkeypatch):
    c,job,record=batch_run
    from piriview.app import batch_statistics
    monkeypatch.setattr(batch_statistics,'calculate_case',lambda *a,**k:pytest.fail('Export recalculated'))
    original=[read_result(job_path(c.batch.store,job),r) for r in record['cases']]
    assert all(len(h.counts)==8 for r in original for h in r.histograms if h.status=='ok')
    profile=StatisticsExportProfile(('mean',),('Results','Per-slice'),('Calculated at (UTC)',),False,format='csv_zip')
    out=tmp_path/'selected.zip';c.batch.export_statistics_job(job,out,'csv_zip',profile=profile)
    with ZipFile(out) as z:
        assert 'histograms.csv' not in z.namelist() and 'summary.csv' not in z.namelist()
        rows=decoded_csv(z,'results_long.csv');slices=decoded_csv(z,'per_slice.csv')
        assert {row['Metric ID'] for row in rows}=={"'mean"}
        assert all('Unit' in row and 'Scope ID' in row and 'Source key' in row for row in rows)
        assert all('Case' not in row and 'Series name' not in row and 'Label name' not in row for row in rows)
        assert {row['Slice (1-based)'] for row in slices}=={'1','2'}
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['result_digests']==[r.result_digest for r in original]
        for entry in manifest['files']:assert sha256(z.read(entry['path'])).hexdigest()==entry['sha256']
        exported=json.loads(z.read('analyses.json'))
        assert all('source_names' not in r and 'region_names' not in r and not r['histograms'] for r in exported)
        assert all({m['metric_id'] for m in r['metrics']}=={'mean'} for r in exported)
        for result, data in zip(original,exported):
            assert [m['value'] for m in data['metrics']]==[m.value for m in result.metrics if m.metric_id=='mean']
    assert [read_result(job_path(c.batch.store,job),r) for r in record['cases']]==original


def test_histogram_units_and_xlsx_selected_sheets(batch_run,tmp_path):
    c,job,record=batch_run
    profile=StatisticsExportProfile(tables=('Summary','Histograms'))
    c.batch.export_statistics_job(job,tmp_path/'summary.xlsx','xlsx',profile=profile)
    with ZipFile(tmp_path/'summary.xlsx') as z:
        xml=ET.fromstring(z.read('xl/workbook.xml'))
        sheets={node.attrib['name'] for node in xml.findall('.//{*}sheet')}
        assert {'Cases','Summary','Histograms','Provenance','Sources'}<=sheets
        assert 'Results' not in sheets and 'Per-slice' not in sheets
        assert not any(ET.fromstring(z.read(n)).findall('.//{*}f') for n in z.namelist() if n.startswith('xl/worksheets/sheet'))
    profile=replace(profile,format='csv_zip')
    c.batch.export_statistics_job(job,tmp_path/'hist.zip','csv_zip',profile=profile)
    with ZipFile(tmp_path/'hist.zip') as z:
        assert 'Unit' in decoded_csv(z,'histograms.csv')[0]


def test_per_case_exports_include_failures_and_are_atomic(batch_run,tmp_path,monkeypatch):
    c,job,record=batch_run
    from piriview.batch.statistics import write_job
    record['cases'][1].update(status='failed',reason='Synthetic failure',run_id='',result_digest='')
    write_job(job_path(c.batch.store,job),record)
    profile=StatisticsExportProfile(layout='per_case',format='csv_zip')
    target=tmp_path/'per-case';events=c.batch.export_statistics_job(job,target,'csv_zip',profile=profile)
    assert len(events)==1 and events[0].path==str(target/'case_001.zip')
    with ZipFile(target/'case_002.zip') as z:assert 'failed' in z.read('cases.csv').decode()
    manifest=json.loads((target/'manifest.json').read_text())
    assert [r['status'] for r in manifest['cases']]==['succeeded','failed']
    with pytest.raises(FileExistsError):c.batch.export_statistics_job(job,target,'csv_zip',profile=profile)
    import piriview.quantification.exporting as exporting
    original=exporting.export_collection;cancel=Event()
    def stop(*a,**k):
        value=original(*a,**k);cancel.set();return value
    monkeypatch.setattr(exporting,'export_collection',stop)
    with pytest.raises(ExportCancelled):c.batch.export_statistics_job(job,tmp_path/'cancelled','csv_zip',profile=profile,cancel=cancel)
    assert not (tmp_path/'cancelled').exists() and not list(tmp_path.glob('.piriview-export-*'))


def test_missing_metrics_fail_before_output_and_cancellation_preserves_existing(batch_run,tmp_path):
    c,job,record=batch_run
    profile=StatisticsExportProfile(('median',),format='csv_zip')
    with pytest.raises(ValueError,match='not calculated'):c.batch.export_statistics_job(job,tmp_path/'absent.zip','csv_zip',profile=profile)
    assert not (tmp_path/'absent.zip').exists()
    target=tmp_path/'existing.zip';target.write_bytes(b'prior valid export')
    cancel=Event();cancel.set()
    with pytest.raises(ExportCancelled):c.batch.export_statistics_job(job,target,'csv_zip',overwrite=True,cancel=cancel,profile=replace(profile,metric_ids=None))
    assert target.read_bytes()==b'prior valid export'


def test_presets_roundtrip_validation_and_legacy_plan(tmp_path):
    plan=StatisticsPlan(('ct','pet'),('Lesion',),'Tumours','native_stack','z',1,3,
        ('mean','suvbw_mean','ct_range_count'),False,
        ClinicalOptions(ct_low=-190,ct_high=-30,ct_name='SAT range',pet_region='percent_max',pet_threshold=42,
            primary_range=(-190.,-30.,'source'),secondary_range=(2.5,20.,'SUVbw')).record(),histogram_bins=32)
    export=StatisticsExportProfile(('mean',),('Summary','Per-slice'),('Case','Label name'),True,'per_case','csv_zip')
    for kind, value in (('calculation',plan),('export',export)):
        path=tmp_path/(kind+'.json');save_preset(path,value)
        assert load_preset(path,kind)==value
        with pytest.raises(FileExistsError):save_preset(path,value)
        with pytest.raises(ValueError):load_preset(path,'export' if kind=='calculation' else 'calculation')
    record=plan.to_record();record.pop('histogram_bins')
    assert StatisticsPlan.from_record(json.loads(json.dumps(record))).histogram_bins is None
    with pytest.raises(ValueError):replace(plan,histogram_bins=0)
    with pytest.raises(ValueError,match='per-case'):replace(plan,scope='oblique_plane')
    with pytest.raises(ValueError):replace(export,metric_ids=())
    with pytest.raises(ValueError):replace(export,columns=('Value',))


def test_configured_exports_recheck_permissions_before_publication(batch_run,tmp_path,monkeypatch):
    c,job,_=batch_run
    import piriview.app.batch_statistics as batch_statistics
    original=batch_statistics.jobs.require_cases;calls=[]
    def restricted(*args,**kwargs):
        if kwargs.get('export'):
            calls.append(1)
            if len(calls)>1:raise ValueError('Export permission changed')
        return original(*args,**kwargs)
    monkeypatch.setattr(batch_statistics.jobs,'require_cases',restricted)
    with pytest.raises(ValueError,match='permission changed'):
        c.batch.export_statistics_job(job,tmp_path/'blocked.zip','csv_zip',profile=StatisticsExportProfile(format='csv_zip'))
    assert not (tmp_path/'blocked.zip').exists()


def test_batch_ct_pet_options_keep_calibrations_ranges_and_units_separate(tmp_path):
    from types import SimpleNamespace
    from piriview.app.batch_statistics import bindings_for_case, calculate_case
    from piriview.quantification.exporting import export_collection
    from test_statistics_refinements import fusion_pair
    from test_statistics_service import USER
    imaging,segmentation,_,_=fusion_pair()
    prepared=SimpleNamespace(imaging=imaging,segmentation=segmentation,measurements=None)
    case=SimpleNamespace(bindings=(SimpleNamespace(channel_id='ct',dataset_id='image'),
        SimpleNamespace(channel_id='pet',dataset_id='target')),target_map_id='seg')
    label=segmentation.get('seg').labels[0].name
    options=ClinicalOptions(primary_range=(3.,7.,'source'),secondary_range=(105.,110.,'SUVbw'),
        ct_low=3,ct_high=7,ct_name='Custom HU range',pet_region='absolute_suv',pet_threshold=105.)
    plan=StatisticsPlan(('ct','pet'),(label,),metric_ids=('mean','ct_range_count','suvbw_mean','pet_volume_ml'),
        automatic_metrics=False,clinical_options=options.record(),histogram_bins=16)
    requests=bindings_for_case(prepared,case,plan)
    assert requests[0].clinical.source_range==options.primary_range
    assert requests[1].clinical.source_range==options.secondary_range
    result=calculate_case(prepared,requests,USER)
    keys={s.dataset_id:s.source_key for s in result.spec.sources}
    def metric(source,key):return next(m for m in result.metrics if m.source_key==keys[source] and m.metric_id==key)
    assert metric('image','filtered_mean').value==5
    assert metric('image','ct_range_count').value==5
    assert metric('target','suvbw_mean').value==106
    assert metric('image','suvbw_mean').reason=='incompatible_calibration'
    assert all(len(h.counts)==16 for h in result.histograms)
    path=tmp_path/'sources.zip'
    export_collection((result,),path,USER,'csv_zip',freshness=('unverified',),profile=StatisticsExportProfile(format='csv_zip'))
    with ZipFile(path) as z:
        rows=decoded_csv(z,'histograms.csv')
        assert {r['Unit'] for r in rows if r['Source key']=="'"+keys['target']}=={"'SUVbw"}
        assert {r['Unit'] for r in rows if r['Source key']=="'"+keys['image']}=={"'HU"}
