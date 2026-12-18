"""Versioned, case-weighted summaries of retained Statistics comparisons.

No geometry or source access. Called at calculation completion, never at export.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
import statistics

from .comparison import METRICS, SURFACE_METRICS, _pair_metrics
from .runs import digest, canonical_bytes

ALL_METRICS = METRICS + SURFACE_METRICS
POLICY = 'case_macro_sample_sd_v1'
EMPTY_POLICY = 'foreground_excludes_both_empty_v1'
MAX_BYTES = 64 * 1024**2


@dataclass(frozen=True)
class CohortMapping:
    case_id: str
    reference_value: int
    comparison_value: int
    group: str
    origin: str = 'unknown'

    def __post_init__(self):
        from piriview.batch.models import identity
        identity(self.case_id)
        if any(type(v) is not int or v==0 for v in (self.reference_value,self.comparison_value)):
            raise ValueError('Invalid cohort label identity')
        if (type(self.group) is not str or not self.group.strip() or len(self.group)>1024
                or '\x00' in self.group or self.origin not in
                ('unknown','manual','semantic_suggestion_confirmed')):
            raise ValueError('Choose a cohort group and valid mapping origin')


@dataclass(frozen=True)
class CohortOptions:
    mappings: tuple[CohortMapping, ...]
    metric_ids: tuple[str, ...] = ALL_METRICS
    micro: bool = False
    policy: str = POLICY
    empty_policy: str = EMPTY_POLICY

    def __post_init__(self):
        if (type(self.mappings) is not tuple or not 1<=len(self.mappings)<=128*128
                or any(type(m) is not CohortMapping for m in self.mappings)
                or len({(m.case_id,m.group) for m in self.mappings})!=len(self.mappings)
                or type(self.metric_ids) is not tuple or not self.metric_ids
                or len(set(self.metric_ids))!=len(self.metric_ids)
                or not set(self.metric_ids)<=set(ALL_METRICS) or type(self.micro) is not bool
                or self.policy!=POLICY or self.empty_policy!=EMPTY_POLICY):
            raise ValueError('Each case must contribute at most one pair per cohort group; choose valid metrics')

    def validate_selections(self, selections):
        expected={(s.case_id,p.reference_value,p.comparison_value) for s in selections for p in s.pairs}
        actual={(m.case_id,m.reference_value,m.comparison_value) for m in self.mappings}
        if expected!=actual or len(actual)!=len(self.mappings):
            raise ValueError('Cohort mapping must identify every selected label pair exactly once')

    @classmethod
    def from_record(cls, record):
        if type(record) is not dict or set(record)!=set(cls.__dataclass_fields__):
            raise ValueError('Invalid cohort options')
        try:
            return cls(tuple(CohortMapping(**m) for m in record['mappings']),
                       tuple(record['metric_ids']),record['micro'],record['policy'],record['empty_policy'])
        except (TypeError,KeyError) as error:raise ValueError('Invalid cohort options') from error


def default_group(pair):
    # Exact names, not semantic normalization. Visible/editable before calculation.
    return pair.reference_name+' → '+pair.comparison_name


def _distribution(values):
    n=len(values)
    if not n:return dict(eligible_count=0,mean=None,median=None,sd=None,minimum=None,maximum=None,sd_reason='no_eligible_cases')
    # Scaling prevents overflow of the sum / squared deviations for finite distances.
    scale=max(abs(v) for v in values) or 1
    scaled=[v/scale for v in values]
    sd=statistics.stdev(scaled)*scale if n>1 else None
    if sd is not None and not math.isfinite(sd):sd=None
    return dict(eligible_count=n,mean=statistics.fmean(scaled)*scale,
                median=statistics.median(scaled)*scale,sd=sd,minimum=min(values),maximum=max(values),
                sd_reason='' if sd is not None else 'insufficient_cases' if n==1 else 'numeric_overflow')


def summarize(plan, cases, results):
    """Equal-case macro; optional TP/FP/FN micro, never pooled surface geometry."""
    options=plan.cohort_options
    options.validate_selections(plan.case_selections)
    by_case={r.case_id:r for r in results}; states={c['case_id']:c for c in cases}
    pairs={(s.case_id,p.reference_value,p.comparison_value):p for s in plan.case_selections for p in s.pairs}
    grouped=defaultdict(list)
    for mapping in options.mappings:
        key=(mapping.case_id,mapping.reference_value,mapping.comparison_value)
        result=by_case.get(mapping.case_id)
        found=next((p for p in result.pairs if (p.pair.reference_value,p.pair.comparison_value)==key[1:]),None) if result else None
        pair=pairs[key]
        tolerance=pair.tolerance_mm if pair.tolerance_mm is not None else plan.surface_tolerance_mm
        grouped[mapping.group].append((found,states[mapping.case_id],tolerance))
    rows=[]
    def counts(entries):
        valid=[p for p,_,_ in entries if p is not None]
        return dict(case_count=len(entries),failed_case_count=sum(c['status']=='failed' for _,c,_ in entries),
                    failure_reasons=dict(sorted(Counter(c['reason'] or c['status'] for _,c,_ in entries
                        if c['status'] in ('failed','cancelled','changed')).items())),reference_positive=sum(p.status in ('both_present','reference_only') for p in valid),
                    both_empty=sum(p.status=='both_empty_agreement' for p in valid),
                    reference_negative_comparison_positive=sum(p.status=='comparison_only' for p in valid))
    for group,entries in sorted(grouped.items()):
        for metric_id in options.metric_ids:
            tolerances=sorted({t for _,_,t in entries}) if metric_id=='surface_dice' else [None]
            for tolerance in tolerances:
                chosen=[e for e in entries if metric_id!='surface_dice' or e[2]==tolerance]
                values=[]; reasons=Counter();excluded=0; unit='mm' if metric_id in ('hd100_mm','hd95_mm') else 'voxel' if metric_id.endswith('_count') else '1'
                for pair,state,_ in chosen:
                    metric=next((m for m in pair.metrics if m.metric_id==metric_id),None) if pair else None
                    if pair and pair.status=='both_empty_agreement' and metric_id in ('dice','iou'):
                        excluded+=1; reasons['both_empty_excluded']+=1
                    elif metric is None:reasons['case_'+state['status'] if pair is None else 'metric_not_recorded']+=1
                    elif metric.value is None:reasons[metric.reason or 'unavailable']+=1
                    else:values.append(metric.value);unit=metric.unit
                rows.append(dict(group=group,metric_id=metric_id,method_version='1',unit=unit,
                    aggregation='Case-average / macro',tolerance_mm=tolerance,**counts(chosen),
                    **_distribution(values),pooled_value=None,excluded_both_empty=excluded,
                    unavailable_count=len(chosen)-len(values)-excluded,reasons=dict(sorted(reasons.items()))))
        if options.micro:
            totals=[0,0,0]; eligible=0; reasons=Counter()
            for pair,state,_ in entries:
                metrics={m.metric_id:m.value for m in pair.metrics} if pair else {}
                values=[metrics.get(k) for k in ('tp_count','fp_count','fn_count')]
                if any(v is None for v in values):
                    reason=next((m.reason for m in pair.metrics if m.reason), 'overlap_unavailable') if pair else 'case_'+state['status']
                    reasons[reason]+=1;continue
                eligible+=1
                totals=[a+b for a,b in zip(totals,values)]
            for metric in _pair_metrics(*totals)[1]:
                if metric.metric_id not in options.metric_ids:continue
                value=metric.value if eligible else None
                reason_counts=dict(reasons)
                if eligible and metric.reason:reason_counts[metric.reason]=eligible
                rows.append(dict(group=group,metric_id=metric.metric_id,method_version=metric.method_version,unit=metric.unit,
                    aggregation='Pooled / micro',tolerance_mm=None,**counts(entries),eligible_count=eligible,
                    mean=None,median=None,sd=None,minimum=None,maximum=None,sd_reason='not_applicable',
                    pooled_value=value,excluded_both_empty=0,unavailable_count=len(entries)-eligible,
                    reasons=reason_counts))
    return rows


def validate_snapshot(value):
    """Validate the envelope and digest, without regenerating any summary."""
    from .comparison import ComparisonPlan, decode_comparison_result
    from piriview.batch.models import identity
    from piriview.core.provenance import attribution_from_dict
    from datetime import datetime
    expected={'schema_version','job_id','created_at','created_by','software_version','plan','cases','results','summaries','snapshot_digest'}
    if (type(value) is not dict or set(value)!=expected or value['schema_version']!='comparison_cohort:1'
            or len(canonical_bytes(value))>MAX_BYTES):raise ValueError('Invalid retained comparison cohort')
    raw={k:v for k,v in value.items() if k!='snapshot_digest'}
    if value['snapshot_digest']!=digest(raw):raise ValueError('Retained cohort digest changed')
    identity(value['job_id']);attribution_from_dict(value['created_by'])
    try:datetime.fromisoformat(value['created_at'])
    except (TypeError,ValueError) as error:raise ValueError('Invalid cohort time') from error
    if type(value['software_version']) is not str or not value['software_version'] or len(value['software_version'])>128:
        raise ValueError('Invalid cohort software version')
    plan=ComparisonPlan.from_record(value['plan'])
    if plan.cohort_options is None:raise ValueError('Cohort configuration missing')
    if type(value['cases']) is not list or len(value['cases'])!=len(plan.case_selections):raise ValueError('Invalid cohort cases')
    case_fields={'case_id','case_name','patient_id','checkpoint_file_id','checkpoint_sha256','status','reason','run_id','result_digest'}
    for case in value['cases']:
        if type(case) is not dict or set(case)!=case_fields or any(type(v) is not str or len(v)>4096 for v in case.values()):
            raise ValueError('Invalid retained case record')
        identity(case['case_id']);identity(case['checkpoint_file_id'])
        if case['status'] not in ('pending','running','succeeded','failed','cancelled','changed'):
            raise ValueError('Invalid retained case status')
    if tuple(c['case_id'] for c in value['cases'])!=tuple(s.case_id for s in plan.case_selections):raise ValueError('Cohort cases differ from plan')
    if type(value['results']) is not list or len(value['results'])>128:raise ValueError('Invalid cohort result count')
    results=tuple(decode_comparison_result(r) for r in value['results'])
    by_case={r.case_id:r for r in results}
    if len(by_case)!=len(results):raise ValueError('Duplicate cohort result')
    for case,selection in zip(value['cases'],plan.case_selections):
        result=by_case.get(case['case_id'])
        if bool(case['run_id'])!=(result is not None):raise ValueError('Missing retained cohort result')
        if result and (result.run_id!=case['run_id'] or result.result_digest!=case['result_digest']
                or result.checkpoint_sha256!=case['checkpoint_sha256'] or result.pairs and
                (result.reference.segmentation_id!=selection.reference_id or result.comparison.segmentation_id!=selection.comparison_id
                 or tuple(p.pair for p in result.pairs)!=selection.pairs)
                or result.surface_tolerance_mm!=plan.surface_tolerance_mm):raise ValueError('Cohort result differs from frozen configuration')
    if type(value['summaries']) is not list or len(value['summaries'])>128*128*20:raise ValueError('Invalid summary count')
    fields={'group','metric_id','method_version','unit','aggregation','tolerance_mm','case_count',
        'reference_positive','both_empty','reference_negative_comparison_positive','eligible_count',
        'mean','median','sd','minimum','maximum','sd_reason','pooled_value','excluded_both_empty',
        'unavailable_count','reasons','failed_case_count','failure_reasons'}
    count_fields=('case_count','reference_positive','both_empty','reference_negative_comparison_positive',
                  'eligible_count','excluded_both_empty','unavailable_count','failed_case_count')
    numeric_fields=('mean','median','sd','minimum','maximum','pooled_value','tolerance_mm')
    keys=set();groups={m.group for m in plan.cohort_options.mappings}
    for row in value['summaries']:
        if type(row) is not dict or set(row)!=fields:raise ValueError('Invalid summary schema')
        if (row['group'] not in groups or row['metric_id'] not in plan.cohort_options.metric_ids
                or row['method_version']!='1' or row['aggregation'] not in ('Case-average / macro','Pooled / micro')
                or any(type(row[k]) is not int or not 0<=row[k]<=128 for k in count_fields)
                or any(row[k] is not None and (type(row[k]) not in (float,int) or not math.isfinite(row[k])) for k in numeric_fields)):
            raise ValueError('Invalid summary value')
        expected_unit='mm' if row['metric_id'] in ('hd100_mm','hd95_mm') else 'voxel' if row['metric_id'].endswith('_count') else '1'
        if row['unit']!=expected_unit or row['eligible_count']+row['unavailable_count']+row['excluded_both_empty']!=row['case_count']:
            raise ValueError('Invalid summary units or eligibility counts')
        if row['aggregation']=='Pooled / micro' and (not plan.cohort_options.micro or row['metric_id'] in SURFACE_METRICS):
            raise ValueError('Invalid pooled metric')
        if (row['metric_id']=='surface_dice')!=(row['tolerance_mm'] is not None):raise ValueError('Invalid summary tolerance')
        for key in ('reasons','failure_reasons'):
            if type(row[key]) is not dict or any(type(k) is not str or len(k)>4096 or type(v) is not int or not 1<=v<=128 for k,v in row[key].items()):
                raise ValueError('Invalid summary reasons')
        key=(row['group'],row['metric_id'],row['aggregation'],row['tolerance_mm'])
        if key in keys:raise ValueError('Duplicate cohort summary')
        keys.add(key)
    return plan,results
