"""Administrator review and one-publication gather of compact Reviewer returns."""
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import tempfile
from uuid import uuid4
import zipfile

from piriview.batch.assignment_return import inspect_return
from piriview.batch.models import (CaseComment, CaseFieldValue, Checkpoint,
    GatherRecord, ReturnReceipt, with_accepted_invitation)
from piriview.batch.storage import mutation_lock, source_bindings
from piriview.core.provenance import Attribution, UserIdentity, attribution_from_dict
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import SourceResolver, hash_file
from piriview.project.service import prepare_workspace


@dataclass(frozen=True)
class ReturnedCase:
    record: dict
    document: object
    current: object
    latest: int
    conflicts: tuple
    existing: dict
    currently_assigned: bool


@dataclass(frozen=True)
class PendingReturnClaim:
    invitation_id: str
    reviewer: UserIdentity


@dataclass(frozen=True)
class ReturnReview:
    package: object
    sha256: str
    cases: tuple[ReturnedCase, ...]
    reviewer_name: str
    reviewer_current: bool
    pending_claim: PendingReturnClaim | None = None


def _fields(items, allowed, definitions):
    if not isinstance(items, list) or len(items) != len({x.get('field_id') for x in items}):
        raise ValueError('Invalid returned fields')
    result = {}
    for raw in items:
        if not isinstance(raw, dict) or set(raw) != {'field_id', 'value', 'recorded_by'}:
            raise ValueError('Invalid returned field')
        fid = raw['field_id']
        if fid not in allowed or fid not in definitions:
            raise ValueError('Returned field is not assigned to this case')
        field = CaseFieldValue(fid, raw['value'], attribution_from_dict(raw['recorded_by']))
        definition = definitions[fid]
        if (definition.kind == 'category' and field.value not in definition.categories
                or definition.kind == 'scalar' and type(field.value) not in (int, float)
                or definition.kind == 'text' and not isinstance(field.value, str)):
            raise ValueError('Returned field does not match the current project schema')
        result[fid] = field
    return result


def _source_match(returned, record, current, case):
    expected = {(s.key, s.size, s.sha256) for s in current.sources}
    if ({(s.key, s.size, s.sha256) for s in returned.sources} != expected
            or {(s['key'], s['size'], s['sha256']) for s in record['sources']} != expected
            or record['image_bindings'] != [asdict(b) for b in case.bindings]
            or {s.descriptor.dataset_id for s in returned.series} !=
               {s.descriptor.dataset_id for s in current.series}):
        raise ValueError('Return source image identity does not match the authoritative Batch case')


def review_return(store, path, *, resolve_account=None):
    """Read and validate every returned case against the current authoritative source."""
    store.require('admin')
    store.verify_current()
    package = inspect_return(path)
    manifest = package.manifest
    if manifest['source_project_id'] != store.catalogue.definition.project_id:
        raise ValueError('Return belongs to another Batch project')
    assignment = next((a for a in store.catalogue.assignments
        if a.assignment_id == manifest['assignment_id']), None)
    if assignment is None:
        raise ValueError('Return assignment or Reviewer identity does not match')
    claim = None
    if assignment.recipient_kind == 'pending':
        invitation = next((i for i in store.catalogue.invitations
            if i.invitation_id == assignment.recipient_id and i.accepted_by is None
            and i.role == 'reviewer'), None)
        if invitation is None:
            raise ValueError('The pending Reviewer invitation was removed or changed')
        if not callable(resolve_account):
            raise ValueError('Sign in online to link this email invitation to the returning Reviewer')
        verified = resolve_account(invitation.email)
        if not isinstance(verified, UserIdentity) or verified.user_id != manifest['reviewer_id']:
            raise ValueError('The verified account for the invited email does not match the returned Reviewer')
        # Preflight collisions without accepting the invitation or writing the catalogue.
        with_accepted_invitation(store.catalogue, invitation.invitation_id, verified)
        claim = PendingReturnClaim(invitation.invitation_id, verified)
    elif assignment.recipient_id != manifest['reviewer_id']:
        raise ValueError('Return assignment or Reviewer identity does not match')
    member = next((m for m in store.catalogue.members
                   if m.user.user_id == manifest['reviewer_id']), None)
    reviewer_current = member is not None and member.roles == ('reviewer',)
    ledger = store.data_root / 'assignments' / assignment.assignment_id / 'handout.json'
    from piriview.batch.package_io import _read_json, MAX_PACKAGE_MANIFEST
    evidence = _read_json(ledger, MAX_PACKAGE_MANIFEST, 'handout revision')
    if evidence.get('assignment_id') != assignment.assignment_id:
        raise ValueError('Handout lineage does not match this assignment')
    records = []
    with zipfile.ZipFile(package.path) as archive, tempfile.TemporaryDirectory(
            prefix='.return-review-', dir=store.path.parent) as temporary:
        for record in manifest['cases']:
            cid = record['case_id']
            if record['handout_revision'] > evidence['reserved']:
                raise ValueError('Return refers to an unknown future handout revision')
            case = store.catalogue.case(cid)
            current, resolver = store.read_case(cid)
            path = Path(temporary) / (cid + '.piriview')
            with archive.open(f'cases/{cid}.piriview') as source, path.open('xb') as output:
                while block := source.read(4 * 1024**2):
                    output.write(block)
            returned = ProjectSerializer.load(path)
            _source_match(returned, record, current, case)
            if (set(record['mask_ids']) != {m.segmentation_id for m in returned.masks}
                    or returned.measurements or returned.analyses.records):
                raise ValueError('Return scientific payload does not match its Reviewer mask inventory')
            owner = {}
            for mask in returned.masks:
                info = record['provenance'][mask.segmentation_id]
                if (not isinstance(info, dict) or info.get('kind') not in ('editable_copy', 'reviewer_added')
                        or info.get('assignment_id') != assignment.assignment_id
                        or info.get('case_id') != cid or info.get('reviewer_id') != manifest['reviewer_id']):
                    raise ValueError('Returned segmentation has invalid Reviewer lineage')
                owner[mask.segmentation_id] = info
            source_resolver = SourceResolver(returned.sources, path)
            for source in returned.sources:
                source_resolver.locate(source.key, resolver.paths[source.key])
            prepare_workspace(returned, source_resolver)  # GEOM and project owner validate grids/links.
            definitions = {f.field_id: f for f in store.catalogue.definition.case_fields}
            _fields(record['baseline_fields'], set(case.case_field_ids), definitions)
            values = _fields(record['fields'], set(case.case_field_ids), definitions)
            for raw in record['comments']:
                if not isinstance(raw, dict) or set(raw) != {'comment_id', 'body', 'recorded_by'}:
                    raise ValueError('Invalid returned comment')
                comment = CaseComment(raw['comment_id'], raw['body'], attribution_from_dict(raw['recorded_by']))
                if comment.recorded_by.user_id != manifest['reviewer_id']:
                    raise ValueError('Reviewer comment identity changed')
            history = [r for r in store.catalogue.return_receipts
                if (r.assignment_id, r.reviewer_id, r.case_id) ==
                   (assignment.assignment_id, manifest['reviewer_id'], cid)]
            latest = max((r.revision for r in history), default=0)
            if record['return_revision'] <= latest:
                matching = next((r for r in history if r.revision == record['return_revision']), None)
                if matching is None or matching.package_sha256 != manifest['manifest_sha256']:
                    raise ValueError('Older or conflicting returned case revision')
            previous = {}
            for gather in store.catalogue.gathers:
                if (gather.assignment_id, gather.reviewer_id, gather.case_id) == (
                        assignment.assignment_id, manifest['reviewer_id'], cid):
                    previous[gather.reviewer_mask_id] = gather
            baseline = _fields(record['baseline_fields'], set(case.case_field_ids), definitions)
            main = {v.field_id: v for v in case.current.fields}
            for fid in set(baseline) | set(values):
                before = baseline[fid].value if fid in baseline else None
                after = values[fid].value if fid in values else None
                if before != after and fid in values and values[fid].recorded_by.user_id != manifest['reviewer_id']:
                    raise ValueError('Returned field change lacks Reviewer attribution')
            conflicts = tuple(fid for fid in set(baseline) | set(values)
                if (baseline.get(fid).value if fid in baseline else None) !=
                   (values.get(fid).value if fid in values else None)
                and (baseline.get(fid).value if fid in baseline else None) !=
                    (main.get(fid).value if fid in main else None)
                and (values.get(fid).value if fid in values else None) !=
                    (main.get(fid).value if fid in main else None))
            records.append(ReturnedCase(record, returned, case, latest, conflicts, previous,
                                        cid in assignment.case_ids))
    return ReturnReview(package, manifest['manifest_sha256'], tuple(records),
        claim.reviewer.username if claim else member.user.username if member else manifest['reviewer_name'],
        reviewer_current, claim)


def gather_return(store, path, *, mask_choices=None, field_choices=None, expected_digest=None,
                  case_ids=None, resolve_account=None, expected_return_sha256=None, fail_at=None):
    """Gather selected work and any verified pending recipient claim atomically."""
    mask_choices = mask_choices or {}
    field_choices = field_choices or {}
    with mutation_lock(store.lock_path):
        store.verify_current(); store.require('admin')
        if expected_digest is not None and store.digest != expected_digest:
            raise ValueError('Batch changed during return review; reopen the return')
        review = review_return(store, path, resolve_account=resolve_account)
        if expected_return_sha256 is not None and review.sha256 != expected_return_sha256:
            raise ValueError('The returned assignment changed during review; reopen it')
        available = {result.record['case_id'] for result in review.cases}
        selected = tuple(available) if case_ids is None else tuple(case_ids)
        if len(selected) != len(set(selected)) or not set(selected) <= available:
            raise ValueError('Select cases from this returned assignment only')
        selected = set(selected)
        catalogue = store.catalogue
        staged, updates, gathers, receipts = [], {}, list(catalogue.gathers), list(catalogue.return_receipts)
        try:
            for result in review.cases:
                record, old = result.record, result.current
                cid = record['case_id']
                if cid not in selected:
                    continue  # Skip the whole case, including fields, comments and receipts.
                if record['return_revision'] <= result.latest:
                    continue  # Exact package/revision already gathered; never apply it twice.
                main, resolver = store.read_case(cid)
                masks = {m.segmentation_id: m for m in main.masks}
                fields = {f.field_id: f for f in old.current.fields}
                baseline = _fields(record['baseline_fields'], set(old.case_field_ids),
                    {f.field_id: f for f in catalogue.definition.case_fields})
                returned_fields = _fields(record['fields'], set(old.case_field_ids),
                    {f.field_id: f for f in catalogue.definition.case_fields})
                for fid in set(baseline) | set(returned_fields):
                    base = baseline.get(fid).value if fid in baseline else None
                    new = returned_fields.get(fid).value if fid in returned_fields else None
                    if base == new:
                        continue
                    current = fields.get(fid).value if fid in fields else None
                    if current == new:
                        continue  # Already gathered or independently set to the returned value.
                    choice = field_choices.get((cid, fid))
                    if current != base and choice not in ('reviewer', 'current', 'skip'):
                        raise ValueError('Resolve the returned case-field conflict before gathering')
                    if choice not in (None, 'reviewer', 'current', 'skip'):
                        raise ValueError('Invalid returned field decision')
                    if current == base or choice == 'reviewer':
                        if fid in returned_fields:
                            fields[fid] = returned_fields[fid]
                        else:
                            fields.pop(fid, None)
                    if fail_at == 'field':
                        raise ValueError('Injected gather field failure')
                comments = {c.comment_id: c for c in old.comments}
                for raw in record['comments']:
                    comment = CaseComment(raw['comment_id'], raw['body'],
                                          attribution_from_dict(raw['recorded_by']))
                    if comment.comment_id in comments and comments[comment.comment_id] != comment:
                        raise ValueError('Returned comment identity conflicts with the Batch case')
                    comments[comment.comment_id] = comment
                    if fail_at == 'comment':
                        raise ValueError('Injected gather comment failure')
                planned = []
                for mask in result.document.masks:
                    mid = mask.segmentation_id
                    if any(g.assignment_id == review.package.manifest['assignment_id']
                           and g.reviewer_id == review.package.manifest['reviewer_id']
                           and g.case_id == cid and g.reviewer_mask_id == mid
                           and g.return_revision == record['return_revision'] for g in gathers):
                        continue
                    prior = result.existing.get(mid)
                    default = ('update' if prior and prior.target_mask_id in masks else
                               'skip' if result.latest else 'new')
                    choice = mask_choices.get((cid, mid), default)
                    if choice not in ('new', 'update', 'keep_both', 'skip'):
                        raise ValueError('Invalid segmentation gather decision')
                    if choice == 'skip':
                        continue
                    if choice == 'update':
                        if prior is None or prior.target_mask_id not in masks:
                            raise ValueError('No gathered lineage exists to update')
                        target = prior.target_mask_id
                    else:
                        target = 'seg:gather:' + uuid4().hex
                        if target in masks:
                            raise ValueError('Gathered segmentation identity collision')
                    rewritten = replace(mask, segmentation_id=target,
                        name=f'{review.reviewer_name} — {mask.name}')
                    masks[target] = rewritten
                    planned.append((mid, target, 'update' if choice == 'update' else
                                    'keep_both' if choice == 'keep_both' else 'new'))
                    if fail_at == 'second_segmentation' and len(planned) == 2:
                        raise ValueError('Injected gather failure')
                scientific_changed = bool(planned) or (
                    tuple(sorted(fields.values(), key=lambda f: f.field_id)) != old.current.fields)
                new_comments = tuple(comments.values())
                checkpoint_id = old.current.file_id
                if scientific_changed:
                    checkpoint_id = uuid4().hex
                    destination = store.checkpoint_path(cid, checkpoint_id)
                    if destination.exists():
                        raise ValueError('Checkpoint identity collision')
                    output = replace(main, masks=tuple(masks.values()), segment_selection=None,
                        project_provenance=main.project_provenance.saved_by(store.user))
                    # Validate the complete proposed scientific case against authoritative images.
                    prepared = prepare_workspace(output, resolver)
                    ProjectSerializer.save(output, destination)
                    staged.append(destination)
                    restored = ProjectSerializer.load(destination)
                    if source_bindings(restored, {b.dataset_id: b.channel_id for b in old.bindings}) != old.bindings:
                        raise ValueError('Gather changed the authoritative source bindings')
                    from piriview.batch.geometry import audit_project_document, require_geometry_ready
                    require_geometry_ready(audit_project_document(cid, checkpoint_id,
                        hash_file(destination), restored, prepared,
                        required_image_ids={b.dataset_id for b in old.bindings}),
                        'gathering returned segmentations')
                    if fail_at == 'publish':
                        raise ValueError('Injected gather publish failure')
                    checkpoint = Checkpoint(checkpoint_id, hash_file(destination),
                        Attribution.capture(store.user), old.current.notes, old.current.coverage,
                        old.bindings, tuple(sorted(fields.values(), key=lambda f: f.field_id)))
                    updates[cid] = replace(old, checkpoints=old.checkpoints + (checkpoint,),
                        segmentation_ids=tuple(masks),
                        workflow_state='saved' if planned or checkpoint.fields != old.current.fields else old.workflow_state,
                        comments=new_comments)
                elif new_comments != old.comments:
                    updates[cid] = replace(old, comments=new_comments)
                for mid, target, action in planned:
                    gathers.append(GatherRecord(review.package.manifest['assignment_id'],
                        review.package.manifest['reviewer_id'], cid, mid, target,
                        record['return_revision'], review.sha256, checkpoint_id, action))
                receipts.append(ReturnReceipt(review.package.manifest['assignment_id'],
                    review.package.manifest['reviewer_id'], cid, record['return_revision'],
                    review.sha256, checkpoint_id))
            if not updates and len(receipts) == len(catalogue.return_receipts):
                return review
            if fail_at == 'concurrent':
                raise ValueError('Injected concurrent revision change')
            store.verify_current()
            updated = replace(catalogue,
                cases=tuple(updates.get(c.case_id, c) for c in catalogue.cases),
                gathers=tuple(gathers), return_receipts=tuple(receipts))
            if review.pending_claim is not None:
                updated = with_accepted_invitation(updated, review.pending_claim.invitation_id,
                                                   review.pending_claim.reviewer)
            else:
                updated = replace(updated, revision=catalogue.revision + 1)
            store._publish(updated)
            return review
        except Exception:
            for destination in staged:
                destination.unlink(missing_ok=True)
            raise
