"""Selected checkpoint export; BatchStore remains the permission/state owner."""
from dataclasses import asdict
from pathlib import Path

from piriview.batch.storage import check_cancel, source_bindings
from piriview.project.exporting import new_export_folder, write_case_files, _json
from piriview.project.sources import hash_file


def export_cases(store, case_ids, destination, *, include_names=False, binary_masks=False, cancel=None):
    store.verify_current()
    ids = tuple(case_ids)
    if not ids or len(ids) != len(set(ids)):
        raise ValueError('Choose distinct cases for export')
    cases = []
    for case_id in ids:
        case = store.catalogue.case(case_id)
        if case is None:
            raise ValueError('An export case is no longer in this project')
        store.require('export', case_id=case_id)
        cases.append(case)
    with new_export_folder(destination) as stage:
        entries = []
        for index, case in enumerate(cases, 1):
            check_cancel(cancel)
            store.verify_current()
            store.require('export', case_id=case.case_id)
            document, resolver = store.read_checkpoint(case.case_id, case.current.file_id)
            channels = {binding.dataset_id: binding.channel_id for binding in case.bindings}
            if source_bindings(document, channels) != case.bindings:
                raise ValueError('Checkpoint associations differ from the selected case')
            folder = f'case_{index:03d}'
            context = dict(case_id=case.case_id, checkpoint_sha256=case.current.sha256,
                checkpoint_file_id=case.current.file_id, review_status=case.status,
                coverage=case.current.coverage, review_history=[asdict(r) for r in case.reviews
                    if r.checkpoint_file_id == case.current.file_id])
            if include_names:
                context.update(case_name=case.name, patient_group=case.patient_id)
            write_case_files(document, resolver, stage / folder, channels=channels, context=context,
                include_names=include_names, binary_masks=binary_masks, cancel=cancel)
            entries.append(dict(case_id=case.case_id, folder=folder,
                manifest_sha256=hash_file(stage / folder / 'case_manifest.json')))
            del document, resolver
        # Recheck all original sources and permissions before publishing the whole folder.
        for case in cases:
            check_cancel(cancel)
            store.require('export', case_id=case.case_id)
            document, resolver = store.read_checkpoint(case.case_id, case.current.file_id)
            if resolver.resolve():
                raise ValueError('Original case source changed during export')
            del document, resolver
        store.verify_current()
        _json(stage / 'project_manifest.json', dict(format='PiriView project image and segmentation export',
            schema_version=1, project_id=store.catalogue.definition.project_id, cases=entries))
        check_cancel(cancel)
    return Path(destination).absolute()
