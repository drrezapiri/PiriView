"""Batch Workspace coordinator invoking the shared statistics service per case."""
from dataclasses import replace
from time import sleep
from piriview import __version__
from piriview.batch import statistics as jobs
from piriview.batch.storage import mutation_lock
from piriview.project.service import prepare_workspace
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.service import StatisticsService
from piriview.quantification.models import CalculationCancelled, CalculationError, Limits
from piriview.quantification.clinical import ClinicalOptions
from piriview.app.statistics_selection import explicit_bindings, configured_bindings
from piriview.quantification.comparison import ComparisonPlan, ComparisonResult, calculate_comparison


def bindings_for_case(prepared,case,plan):
    sources=[]
    for channel in plan.channels:
        matches=[b.dataset_id for b in case.bindings if b.channel_id==channel]
        if len(matches)!=1:raise ValueError('Missing or ambiguous source channel: '+channel)
        sources.append(matches[0])
    if plan.case_selections:
        selections=tuple(row for row in plan.case_selections if row.case_id==case.case_id)
        if not selections:raise ValueError('Saved Statistics selection is missing this case')
        regions=[]
        for selection in selections:
            maps=[m for m in prepared.segmentation.maps() if m.segmentation_id==selection.segmentation_id]
            if len(maps)!=1:raise ValueError('Saved segmentation identity is missing or ambiguous: '+selection.segmentation_id)
            item=maps[0]
            for frozen in selection.labels:
                labels=[label for label in item.labels if label.value==frozen.value and label.name==frozen.name]
                if len(labels)!=1:
                    raise ValueError('Saved label identity changed: '+frozen.name+' ('+str(frozen.value)+')')
                regions.append((item.segmentation_id,frozen.value))
    else:
        # Schema-1 jobs keep their recorded literal-name/template behavior.
        if plan.segmentation_name:
            maps=[m for m in prepared.segmentation.maps() if m.name==plan.segmentation_name]
        else:
            maps=[m for m in prepared.segmentation.maps() if m.segmentation_id==case.target_map_id]
        if len(maps)!=1:raise ValueError('Missing or ambiguous segmentation: '+(plan.segmentation_name or 'case template target'))
        item=maps[0];regions=[]
        for name in plan.labels:
            labels=[l for l in item.labels if l.name==name]
            if len(labels)!=1:raise ValueError('Missing or ambiguous label: '+name)
            regions.append((item.segmentation_id,labels[0].value))
    bindings=explicit_bindings(prepared.imaging,prepared.segmentation,prepared.measurements,tuple(regions),tuple(sources),plan.scope,
        axis=plan.axis,first=plan.first,last=plan.last)
    configured = configured_bindings(prepared.imaging,bindings,plan.metric_ids,ClinicalOptions.from_record(plan.clinical_options),plan.preset,automatic=plan.automatic_metrics and plan.preset is None)
    if plan.histogram_bins is not None:
        configured = tuple(replace(b,histogram=replace(b.histogram,bin_count=plan.histogram_bins) if b.histogram else None) for b in configured)
    return configured


def calculate_case(prepared,bindings,user,cancel=None,progress=None,limits=Limits()):
    """Use the same snapshot, numerical, result and cancellation owner as the palette."""
    service=StatisticsService(OwnerInputs(prepared.imaging,prepared.segmentation,prepared.measurements),limits=limits)
    service.DEBOUNCE_SECONDS=0
    try:
        run=service.submit(bindings,user)
        while service.busy:
            if cancel and cancel.is_set():service.cancel(run)
            for status in service.poll():
                if progress:progress(status.progress)
            if service.busy:sleep(.01)
        status=service.status(run)
        if status.state=='cancelled':raise CalculationCancelled()
        if status.state!='succeeded':raise CalculationError(status.reason or 'calculation_failed')
        return service.result(run)
    finally:
        service.close()
        while service.busy:
            service.poll();sleep(.01)


def execute_job(store,job_id,cancel=None,progress=None):
    path=jobs.job_path(store,job_id)
    with mutation_lock(path/'run.lock'):
        record=jobs.read_job(store,job_id)
        if record['software_version']!=__version__:raise ValueError('Resume with the original software version, or start a new statistics run')
        plan=(ComparisonPlan.from_record(record['plan']) if record['schema_version'] in (4,6,7)
              else jobs.StatisticsPlan.from_record(record['plan']))
        for index,row in enumerate(record['cases']):
            if cancel and cancel.is_set():break
            def report(value):
                if progress:progress((index+value)/len(record['cases']),f'{index+1}/{len(record["cases"])} · {row["case_name"]}')
            report(0)
            try:
                store.verify_current();case=store.catalogue.case(row['case_id'])
                if (case.current.file_id,case.current.sha256)!=(row['checkpoint_file_id'],row['checkpoint_sha256']):
                    row.update(status='changed',reason='Case checkpoint changed; start a new run for its current inputs')
                    jobs.write_job(path,record);continue
                # Validate original bytes even when resuming an already completed case.
                document,resolver=store.read_case(case.case_id)
                if resolver.resolve():raise ValueError('Missing or changed original source files')
                if row['status']=='succeeded':
                    result=jobs.read_result(path,row)
                    if isinstance(result,ComparisonResult)!=isinstance(plan,ComparisonPlan):
                        raise ValueError('Saved statistics result type differs from job plan')
                    report(1);continue
                if isinstance(plan,ComparisonPlan) and (path/(case.case_id+'.json')).exists():
                    raise ValueError('An existing comparison result is retained; start a new job instead of overwriting it')
                row.update(status='running',reason='');jobs.write_job(path,record)
                prepared=prepare_workspace(document,resolver)
                try:
                    if isinstance(plan,ComparisonPlan):
                        selected=next(item for item in plan.case_selections if item.case_id==case.case_id)
                        result=calculate_comparison(prepared,case,selected,store.user,cancel,
                                                    lambda p:report(.1+.88*p), surface_tolerance_mm=plan.surface_tolerance_mm)
                    else:
                        bindings=bindings_for_case(prepared,case,plan)
                        result=calculate_case(prepared,bindings,store.user,cancel,lambda p:report(.1+.88*p))
                finally:
                    del prepared,document
                if cancel and cancel.is_set():raise CalculationCancelled()
                store.verify_current()
                jobs.save_result(path,row,result)
                row.update(status='succeeded',reason='',run_id=result.run_id,result_digest=result.result_digest)
                del result
            except CalculationCancelled:
                row.update(status='cancelled',reason='Cancelled; completed cases are retained')
                jobs.write_job(path,record);break
            except (ValueError,OSError,CalculationError,MemoryError) as error:
                row.update(status='failed',reason=(getattr(error,'reason',None) or str(error) or 'Working memory limit exceeded')[:4096])
            jobs.write_job(path,record);report(1)
        if record['schema_version']==7:jobs.save_cohort(path,record,store.user)
        return record


def export_job(store,job_id,path,format_,*,overwrite=False,cancel=None,profile=None,snapshot_digest=None):
    if profile is not None:
        from piriview.quantification.export_profile import StatisticsExportProfile
        if type(profile) is not StatisticsExportProfile or profile.format != format_:
            raise ValueError('Export format differs from the reviewed profile')
    record=jobs.read_job(store,job_id)
    if record['schema_version'] in (4,6,7):
        if profile is not None:
            raise ValueError('Comparison export uses exact saved values without quantitative export filters')
        from piriview.quantification.exporting import export_comparison_collection
        jobs.require_cases(store,tuple(c['case_id'] for c in record['cases']),export=True)
        snapshot=jobs.read_cohort(jobs.job_path(store,job_id),snapshot_digest,record=record) if record['schema_version']==7 else None
        if record['schema_version']==7 and snapshot is None:raise ValueError('Run this job before exporting its retained cohort')
        if snapshot is not None:record={**record,'cases':snapshot['cases']}
        comparison_results=[];freshness=[]
        for row in record['cases']:
            if cancel is not None and cancel.is_set():
                raise ValueError('Comparison export cancelled')
            if not row['run_id']:continue
            result=jobs.read_result(jobs.job_path(store,job_id),row)
            if not isinstance(result,ComparisonResult):raise ValueError('Saved comparison result type differs from job')
            comparison_results.append(result)
            freshness.append(comparison_freshness(store,row,cancel))
        def verify_access():
            jobs.require_cases(store,tuple(c['case_id'] for c in record['cases']),export=True)
        return export_comparison_collection(tuple(comparison_results),tuple(record['cases']),
            tuple(freshness),path,store.user,format_,overwrite=overwrite,
            cancel=cancel.is_set if cancel else None,before_publish=verify_access,cohort=snapshot)
    jobs.require_cases(store,tuple(c['case_id'] for c in record['cases']),export=True)
    from piriview.quantification.runs import retained_bytes
    results=[];freshness=[];size=0
    for row in record['cases']:
        if cancel and cancel.is_set():
            from piriview.quantification.exporting import ExportCancelled
            raise ExportCancelled('Statistics export cancelled')
        if row['status']=='succeeded':
            result=jobs.read_result(jobs.job_path(store,job_id),row)
            size+=retained_bytes(result)
            if size>64*1024**2:raise ValueError('Cohort export exceeds the 64 MiB result limit; select fewer cases per run')
            results.append(result)
            case=store.catalogue.case(row['case_id'])
            current_checkpoint = (case.current.file_id, case.current.sha256)
            recorded_checkpoint = (row['checkpoint_file_id'], row['checkpoint_sha256'])
            freshness.append('unverified' if current_checkpoint == recorded_checkpoint else 'stale')
    from piriview.quantification.exporting import export_collection
    if profile is not None:
        profile.validate_results(tuple(results))
    def verify_access():
        jobs.require_cases(store,tuple(c['case_id'] for c in record['cases']),export=True)
    guarded_cancel = cancel.is_set if cancel else None
    if profile is not None and profile.layout == 'per_case':
        from piriview.project.exporting import new_export_folder
        from piriview.quantification.runs import canonical_bytes
        from piriview.project.sources import hash_file
        from pathlib import Path
        by_run = {r.run_id: (r, state) for r, state in zip(results, freshness)}
        events, inventory = [], []
        with new_export_folder(path) as stage:
            for index, row in enumerate(record['cases'], 1):
                filename = f'case_{index:03d}.' + ('xlsx' if format_ == 'xlsx' else 'zip')
                selected = by_run.get(row['run_id']) if row['status'] == 'succeeded' else None
                records = export_collection((selected[0],) if selected else (),stage/filename,store.user,format_,
                    freshness=(selected[1],) if selected else (),cancel=guarded_cancel,
                    case_context=(row,),profile=profile,before_publish=verify_access)
                events.extend(replace(event,path=str(Path(path)/filename)) for event in records)
                inventory.append(dict(case_id=row['case_id'],status=row['status'],file=filename,sha256=hash_file(stage/filename)))
            (stage/'manifest.json').write_bytes(canonical_bytes(dict(format='PiriView per-case statistics export',
                schema_version=1,job_id=job_id,export_selection=profile.record(),cases=inventory)))
            from piriview.quantification.exporting import _check
            verify_access()
            _check(guarded_cancel)
        return tuple(events)
    return export_collection(tuple(results),path,store.user,format_,freshness=tuple(freshness),overwrite=overwrite,
        cancel=guarded_cancel,case_context=tuple(record['cases']),profile=profile,before_publish=verify_access)


def export_metric_choices(store, job_id, cancel=None):
    record = jobs.read_job(store, job_id)
    if record['schema_version'] in (4,6,7):return ()
    metrics = []
    for row in record['cases']:
        if cancel and cancel.is_set():raise ValueError('Reading export choices cancelled')
        if row['status'] == 'succeeded':
            result = jobs.read_result(jobs.job_path(store, job_id), row)
            metrics.extend(m.metric_id for m in result.metrics)
    return tuple(dict.fromkeys(metrics))


def comparison_freshness(store, row, cancel=None):
    """Check current input evidence without changing retained values or digests."""
    if cancel is not None and cancel.is_set():raise ValueError('Freshness verification cancelled')
    try:
        store.verify_current();case=store.catalogue.case(row['case_id'])
        if (case.current.file_id,case.current.sha256)!=(row['checkpoint_file_id'],row['checkpoint_sha256']):return 'stale'
        document,resolver=store.read_case(case.case_id)
        resolver.cancel=cancel
        unresolved=resolver.resolve()
        if unresolved:
            # Missing originals cannot be verified; an existing changed original is stale.
            from pathlib import Path
            return 'stale' if any(Path(s.path).is_file() for s in unresolved) else 'unverified'
        return 'current'
    except (ValueError,OSError):
        if cancel is not None and cancel.is_set():raise
        return 'unverified'


def prediction_defaults(choices, selected=None):
    """Reviewable metadata-only suggestions; no AI execution or name guessing."""
    selected=selected or {}; result={}
    for choice in choices:
        accepted=[m for m in choice.segmentations if m.accepted_prediction]
        explicit=next((m for m in accepted if m.segmentation_id==selected.get(choice.case_id)),None)
        comparison=explicit or (accepted[0] if len(accepted)==1 else None)
        references=[m for m in choice.segmentations if m.manual_reference and not m.accepted_prediction]
        reference=references[0] if len(references)==1 else None
        result[choice.case_id]=(reference.segmentation_id if reference else None,
                                comparison.segmentation_id if comparison else None)
    return result
