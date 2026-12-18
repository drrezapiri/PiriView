"""Durable statistics job references within the existing Batch Workspace.

No image, segmentation, navigation or AI runtime ownership. Each completed case
stores the shared immutable AnalysisResult and its exact checkpoint association.
"""
from dataclasses import asdict, dataclass
import json
from uuid import uuid4

from piriview import __version__
from piriview.batch.models import identity, digest as check_digest
from piriview.batch.statistics_selection import SavedCaseSelection, SavedLabel, discover, freeze_choices, freeze_multi_choices
from piriview.quantification.comparison import ComparisonPlan, ComparisonResult, decode_comparison_result, validate_selection
from piriview.batch.storage import atomic_write
from piriview.core.provenance import Attribution, attribution_from_dict
from piriview.project.statistics import decode_result, decode_archive, encode_archive
from piriview.quantification.history import AnalysisArchive, AnalysisPreset
from piriview.quantification.registry import validate_metric_selection
from piriview.quantification.clinical import ClinicalOptions
from piriview.quantification.runs import canonical_bytes

MAX_CASES=128
MAX_RESULT_BYTES=64*1024**2
MAX_JOB_BYTES=8*1024**2
FORMAT='PiriView batch statistics'


@dataclass(frozen=True)
class StatisticsPlan:
    channels: tuple[str,...]
    labels: tuple[str,...]
    segmentation_name: str = ''  # Empty means the case's explicit template target_map_id.
    scope: str = 'volume'
    axis: str = 'z'
    first: int = 0
    last: int = 0
    metric_ids: tuple[str,...] = ('region_count','volume_mm3','mean','minimum','maximum')
    automatic_metrics: bool = True
    clinical_options: tuple = ClinicalOptions().record()
    preset: AnalysisPreset | None = None
    histogram_bins: int | None = None
    case_selections: tuple[SavedCaseSelection, ...] = ()

    def __post_init__(self):
        for values,limit in ((self.channels,8),(self.labels,256)):
            if type(values) is not tuple or not 1<=len(values)<=limit or len(set(values))!=len(values) or any(type(v) is not str or not v.strip() or len(v)>256 for v in values):
                raise ValueError('Choose distinct channel roles and label names')
        if type(self.segmentation_name) is not str or len(self.segmentation_name)>256:
            raise ValueError('Invalid segmentation name')
        if self.scope not in ('volume','native_slice','native_stack'):
            raise ValueError('Batch statistics uses whole volume or explicit native indices; captured planes and ROIs require a per-case selection')
        if self.axis not in ('x','y','z') or type(self.first) is not int or type(self.last) is not int or not 0<=self.first<=self.last<100000:
            raise ValueError('Invalid native slice range')
        if type(self.automatic_metrics) is not bool:raise ValueError('Invalid metric defaults')
        if self.histogram_bins is not None and (type(self.histogram_bins) is not int or not 1 <= self.histogram_bins <= 4096):
            raise ValueError('Histogram bins must be between 1 and 4096')
        validate_metric_selection(self.metric_ids)
        ClinicalOptions.from_record(self.clinical_options)
        if self.preset is not None and (not isinstance(self.preset,AnalysisPreset) or self.preset.scope!=self.scope):
            raise ValueError('Preset scope differs from the batch plan')
        if (type(self.case_selections) is not tuple or len(self.case_selections)>256
                or any(not isinstance(item,SavedCaseSelection) or
                       not {label.name for label in item.labels} <= set(self.labels)
                       for item in self.case_selections)
                or len({(item.case_id,item.segmentation_id) for item in self.case_selections})!=len(self.case_selections)
                or (self.case_selections and {label.name for item in self.case_selections for label in item.labels}
                    !=set(self.labels))):
            raise ValueError('Invalid per-case statistics selection')
        if self.case_selections and self.segmentation_name:
            raise ValueError('A per-case selection cannot use a legacy segmentation name')

    def to_record(self):
        result=asdict(self)
        result['preset']=encode_archive(AnalysisArchive(presets=(self.preset,))) if self.preset else None
        return result

    @classmethod
    def from_record(cls,value):
        keys=set(cls.__dataclass_fields__)
        if type(value) is not dict or not keys-{'histogram_bins','case_selections'} <= set(value) <= keys:
            raise ValueError('Invalid statistics plan')
        def tuples(v):return tuple(tuples(x) for x in v) if isinstance(v,list) else v
        data={k:tuples(v) for k,v in value.items()}
        if 'case_selections' in data:
            rows=data['case_selections']
            if type(rows) is not tuple or len(rows)>256:raise ValueError('Invalid per-case statistics selection')
            parsed=[]
            for row in rows:
                if (type(row) is not dict or set(row)!={'case_id','segmentation_id','labels'}
                        or type(row['labels']) not in (tuple,list) or not 1<=len(row['labels'])<=128):
                    raise ValueError('Invalid saved statistics case selection')
                labels=[]
                for label in row['labels']:
                    if type(label) is not dict or set(label)!={'name','value'}:
                        raise ValueError('Invalid saved statistics label selection')
                    labels.append(SavedLabel(**label))
                parsed.append(SavedCaseSelection(row['case_id'],row['segmentation_id'],tuple(labels)))
            data['case_selections']=tuple(parsed)
        if data['preset'] is not None:
            archive=decode_archive(data['preset'])
            if len(archive.presets)!=1 or archive.records:raise ValueError('Invalid batch preset')
            data['preset']=archive.presets[0]
        return cls(**data)


def require_cases(store,case_ids,*,export=False):
    store.verify_current()
    for case_id in case_ids:
        store.require('read',case_id=case_id)
        if export:store.require('export',case_id=case_id)
        elif not (store.permits('edit',case_id=case_id) or store.permits('export',case_id=case_id)):
            raise ValueError('Statistics requires an assigned Reviewer or project Administrator')


def job_root(store):
    path=store.data_root/'statistics'
    base=store.path.parent.resolve()
    for part in (store.data_root.parent,store.data_root,path):
        if part.is_symlink() or not part.resolve().is_relative_to(base):raise ValueError('Statistics job path escapes the selected project folder')
    path.mkdir(parents=True,exist_ok=True)
    return path


def job_path(store,job_id):
    identity(job_id)
    path=job_root(store)/job_id
    if path.is_symlink():raise ValueError('Statistics job directory cannot be a symbolic link')
    return path


def create_job(store,case_ids,plan):
    if not isinstance(plan,(StatisticsPlan,ComparisonPlan)):raise ValueError('Invalid statistics plan')
    if not 1<=len(case_ids)<=MAX_CASES or len(set(case_ids))!=len(case_ids):raise ValueError('Select 1–128 distinct cases')
    require_cases(store,case_ids)
    if isinstance(plan,ComparisonPlan):
        if tuple(item.case_id for item in plan.case_selections)!=tuple(case_ids):
            raise ValueError('Comparison selection differs from selected cases')
        for item in plan.case_selections:
            validate_selection(store.case_outline(item.case_id),item)
    elif plan.case_selections:
        selected_cases=tuple(dict.fromkeys(item.case_id for item in plan.case_selections))
        if selected_cases!=tuple(case_ids):
            raise ValueError('Saved statistics selection differs from selected cases')
        choices=discover(store,case_ids)
        mapping={case_id:{item.segmentation_id for item in plan.case_selections if item.case_id==case_id}
                 for case_id in case_ids}
        labels={(item.case_id,item.segmentation_id):tuple(label.name for label in item.labels)
                for item in plan.case_selections}
        if freeze_multi_choices(choices,mapping,labels)!=plan.case_selections:
            raise ValueError('Saved segmentation or label identity changed; review the selected cases')
    job_id=uuid4().hex;path=job_path(store,job_id);path.mkdir()
    independent=isinstance(plan,StatisticsPlan) and plan.case_selections and any(
        tuple(label.name for label in item.labels)!=plan.labels for item in plan.case_selections)
    multiple=isinstance(plan,StatisticsPlan) and len({item.case_id for item in plan.case_selections})<len(plan.case_selections)
    version=(7 if plan.cohort_options is not None else 6 if plan.surface_tolerance_mm is not None else 4) if isinstance(plan,ComparisonPlan) else 5 if multiple else 3 if independent else 2 if plan.case_selections else 1
    payload=dict(format=FORMAT,schema_version=version,job_id=job_id,project_id=store.catalogue.definition.project_id,
        software_version=__version__,created_by=asdict(Attribution.capture(store.user)),plan=plan.to_record(),
        cases=[dict(case_id=c.case_id,case_name=c.name,patient_id=c.patient_id,checkpoint_file_id=c.current.file_id,
                    checkpoint_sha256=c.current.sha256,status='pending',reason='',run_id='',result_digest='')
               for c in (store.catalogue.case(i) for i in case_ids)])
    write_job(path,payload)
    return job_id


def write_job(path,payload):
    raw=canonical_bytes(payload)
    if len(raw)>MAX_JOB_BYTES:raise ValueError('Statistics job exceeds metadata limit')
    atomic_write(path/'job.json',raw)


def read_job(store,job_id):
    path=job_path(store,job_id)/'job.json'
    if path.is_symlink() or path.stat().st_size>MAX_JOB_BYTES:raise ValueError('Invalid statistics job metadata')
    value=json.loads(path.read_bytes())
    if type(value) is not dict or set(value)!= {'format','schema_version','job_id','project_id','software_version','created_by','plan','cases'} or value['format']!=FORMAT or type(value['schema_version']) is not int or value['schema_version'] not in (1,2,3,4,5,6,7) or value['job_id']!=job_id or value['project_id']!=store.catalogue.definition.project_id:
        raise ValueError('Statistics job belongs to another project or unsupported format')
    attribution_from_dict(value['created_by'])
    if type(value['software_version']) is not str or len(value['software_version'])>128:raise ValueError('Invalid statistics software version')
    version=value['schema_version']
    plan=ComparisonPlan.from_record(value['plan']) if version in (4,6,7) else StatisticsPlan.from_record(value['plan'])
    if version in (4,6,7) and (version in (6,7))!=(plan.surface_tolerance_mm is not None):
        raise ValueError('Comparison method differs from job schema')
    if version in (4,6,7) and (version==7)!=(plan.cohort_options is not None):
        raise ValueError('Cohort policy differs from job schema')
    independent=version not in (4,6,7) and plan.case_selections and any(
        tuple(label.name for label in item.labels)!=plan.labels for item in plan.case_selections)
    multiple=version not in (4,6,7) and len({item.case_id for item in plan.case_selections})<len(plan.case_selections)
    if (version not in (4,6,7) and ((version==1)!=(not plan.case_selections)
            or (version==2 and independent) or (version==3 and not independent)
            or (version==5)!=multiple or (version in (2,3) and multiple))):
        raise ValueError('Statistics job selection differs from its schema version')
    cases=value['cases']
    if type(cases) is not list or not 1<=len(cases)<=MAX_CASES or any(type(c) is not dict for c in cases):raise ValueError('Invalid statistics case list')
    for case in cases:
        if set(case)!={'case_id','case_name','patient_id','checkpoint_file_id','checkpoint_sha256','status','reason','run_id','result_digest'}:raise ValueError('Invalid statistics case record')
        identity(case['case_id']);identity(case['checkpoint_file_id']);check_digest(case['checkpoint_sha256'])
        if case['status'] not in ('pending','running','succeeded','failed','cancelled','changed'):raise ValueError('Invalid statistics case status')
        if any(type(case[k]) is not str or len(case[k])>4096 for k in case):raise ValueError('Invalid statistics case text')
    if len({c['case_id'] for c in cases})!=len(cases):raise ValueError('Duplicate statistics case')
    if plan.case_selections and tuple(dict.fromkeys(item.case_id for item in plan.case_selections))!=tuple(c['case_id'] for c in cases):
        raise ValueError('Statistics job selection differs from its cases')
    require_cases(store,tuple(c['case_id'] for c in cases))
    return value


def save_result(path,case,result):
    payload=dict(checkpoint_sha256=case['checkpoint_sha256'],case_id=case['case_id'],result=result.to_dict())
    raw=canonical_bytes(payload)
    if len(raw)>MAX_RESULT_BYTES:raise ValueError('Statistics result exceeds case storage limit')
    atomic_write(path/(case['case_id']+'.json'),raw)


def read_result(path,case):
    target=path/(case['case_id']+'.json')
    if target.is_symlink() or target.stat().st_size>MAX_RESULT_BYTES:raise ValueError('Invalid statistics result file')
    payload=json.loads(target.read_bytes())
    if type(payload) is not dict or set(payload)!= {'checkpoint_sha256','case_id','result'} or payload['case_id']!=case['case_id'] or payload['checkpoint_sha256']!=case['checkpoint_sha256']:
        raise ValueError('Statistics result does not match the pinned case checkpoint')
    if type(payload['result']) is not dict:raise ValueError('Invalid saved statistics result')
    result=(decode_comparison_result(payload['result']) if payload['result'].get('schema_version') in ('comparison:1','comparison:2')
            else decode_result(payload['result']))
    if isinstance(result,ComparisonResult) and (result.case_id!=case['case_id'] or
            result.checkpoint_sha256!=case['checkpoint_sha256']):
        raise ValueError('Comparison result does not match the pinned case')
    if case['result_digest'] and (result.result_digest!=case['result_digest'] or result.run_id!=case['run_id']):raise ValueError('Statistics result changed')
    return result


def list_jobs(store):
    store.require('read')
    result=[]
    for path in sorted(job_root(store).iterdir(),key=lambda p:p.name):
        if not path.is_dir() or path.is_symlink():continue
        try:
            record=read_job(store,path.name)
            result.append((record['created_by']['recorded_at'],path.name,record))
        except (ValueError,OSError,KeyError):continue
    return tuple(r[2] for r in sorted(result,reverse=True))


def save_cohort(path, record, user):
    """Append an immutable completion snapshot inside the existing job directory."""
    from piriview.quantification.comparison_cohort import summarize, validate_snapshot
    from piriview.quantification.runs import digest
    from datetime import datetime, timezone
    plan=ComparisonPlan.from_record(record['plan'])
    results=[];size=0
    for row in record['cases']:
        if not row['run_id']:continue
        result=read_result(path,row)
        size+=len(canonical_bytes(result.to_dict()))
        if size>MAX_RESULT_BYTES//2:raise ValueError('Cohort exceeds result memory limit; per-case results are retained')
        results.append(result)
    payload=dict(schema_version='comparison_cohort:1',job_id=record['job_id'],created_at=datetime.now(timezone.utc).isoformat(timespec='microseconds'),
        created_by=asdict(Attribution.capture(user)),software_version=record['software_version'],
        plan=plan.to_record(),cases=record['cases'],results=[r.to_dict() for r in results],
        summaries=summarize(plan,record['cases'],results))
    payload['snapshot_digest']=digest(payload)
    raw=canonical_bytes(payload)
    if len(raw)>MAX_RESULT_BYTES:raise ValueError('Cohort exceeds storage limit; per-case results are retained')
    validate_snapshot(json.loads(raw))
    target=path/('cohort-'+payload['snapshot_digest']+'.json')
    if target.exists():
        if target.is_symlink() or target.read_bytes()!=raw:raise ValueError('Existing cohort is retained; cannot overwrite')
    else:atomic_write(target,raw)
    return payload


def cohort_history(path):
    """Bounded metadata index; snapshots stay in the existing Statistics job."""
    found=[]
    for target in path.glob('cohort-*.json'):
        if target.is_symlink():continue
        try:
            value=read_cohort(path,target.stem[7:])
            found.append((value['created_at'],value['snapshot_digest']))
        except (ValueError,OSError,KeyError):continue
    return tuple(sorted(found,reverse=True))


def read_cohort(path, snapshot_digest=None, *, record=None):
    from piriview.quantification.comparison_cohort import validate_snapshot
    if snapshot_digest is None:
        history=cohort_history(path)
        if not history:return None
        snapshot_digest=history[0][1]
    check_digest(snapshot_digest)
    target=path/('cohort-'+snapshot_digest+'.json')
    if target.is_symlink() or target.stat().st_size>MAX_RESULT_BYTES:raise ValueError('Invalid retained cohort file')
    value=json.loads(target.read_bytes())
    validate_snapshot(value)
    if value['snapshot_digest']!=snapshot_digest or value['job_id']!=path.name:raise ValueError('Cohort identity changed')
    if record is not None:
        pins=lambda rows:tuple((c['case_id'],c['checkpoint_file_id'],c['checkpoint_sha256']) for c in rows)
        if (canonical_bytes(value['plan'])!=canonical_bytes(record['plan']) or
                pins(value['cases'])!=pins(record['cases']) or value['software_version']!=record['software_version']):
            raise ValueError('Retained cohort differs from the pinned job')
    return value
