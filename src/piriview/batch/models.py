"""Strict versioned cohort metadata; never stores live arrays or navigation."""
from dataclasses import asdict, dataclass, replace
from functools import cached_property
import json
import math
import re
from hashlib import sha256

from piriview.core.provenance import Attribution, UserIdentity, LEGACY_ATTRIBUTION, attribution_from_dict


FORMAT = 'PiriView Batch Workspace'
SCHEMA_VERSION = 12
MAX_CASES = 10000
MAX_JSON = 16 * 1024**2
_UNCHANGED = object()


def text(value, label, limit=256, *, empty=False):
    if (not isinstance(value, str) or len(value) > limit or '\x00' in value
            or not empty and not value.strip()):
        raise ValueError(f'Invalid {label}')
    return value


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('Invalid batch identity')
    return value


def digest(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Invalid content digest')


def unique(values, label):
    if len(set(values)) != len(values):
        raise ValueError(f'Duplicate {label}')


@dataclass(frozen=True)
class Member:
    user: UserIdentity
    roles: tuple[str, ...]

    def __post_init__(self):
        if (not isinstance(self.user, UserIdentity) or not isinstance(self.roles, tuple)
                or len(self.roles) != 1 or self.roles[0] not in ('administrator', 'reviewer')):
            raise ValueError('Invalid project member or roles')
        unique(self.roles, 'project role')


@dataclass(frozen=True)
class IdentityMigration:
    """Durable proof of a verified current-authorization change; no secrets."""

    source: UserIdentity
    target: UserIdentity
    performed_by: Attribution
    previous_owner: Attribution | None = None
    previous_role: str | None = None
    assigned_case_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if (not isinstance(self.source, UserIdentity) or not self.source.user_id.startswith('local:')
                or not isinstance(self.target, UserIdentity) or not isinstance(self.performed_by, Attribution)
                or self.performed_by.user_id != self.target.user_id):
            raise ValueError('Invalid verified identity migration')
        from uuid import UUID
        try:
            if str(UUID(self.target.user_id)) != self.target.user_id:
                raise ValueError('Invalid global identity')
        except (TypeError, ValueError) as error:
            raise ValueError('Invalid global identity') from error
        if self.previous_owner is not None and (not isinstance(self.previous_owner, Attribution)
                or self.previous_owner.user_id != self.source.user_id):
            raise ValueError('Invalid former owner evidence')
        if self.previous_role not in (None, 'administrator', 'reviewer'):
            raise ValueError('Invalid former member role')
        if not isinstance(self.assigned_case_ids, tuple):
            raise ValueError('Invalid former case assignments')
        for case_id in self.assigned_case_ids:
            identity(case_id)
        unique(self.assigned_case_ids, 'migration case assignment')


def normalized_invitation_email(value):
    if (not isinstance(value, str) or len(value) > 254 or value != value.strip()
            or value.count('@') != 1 or any(c.isspace() or ord(c) < 32 for c in value)):
        raise ValueError('Enter a valid email address for a pending invitation')
    local, domain = value.split('@')
    if not local or not domain or '.' not in domain:
        raise ValueError('Enter a valid email address for a pending invitation')
    return value.casefold()


@dataclass(frozen=True)
class PendingInvitation:
    """Local invitation; no role is active until the verified recipient accepts."""

    invitation_id: str
    email: str
    role: str
    created_by: Attribution
    accepted_by: Attribution | None = None
    name: str | None = None

    def __post_init__(self):
        identity(self.invitation_id)
        if self.email != normalized_invitation_email(self.email) or self.role not in ('administrator', 'reviewer'):
            raise ValueError('Invalid project invitation')
        if not isinstance(self.created_by, Attribution):
            raise ValueError('Invalid invitation creator')
        if self.accepted_by is not None:
            if not isinstance(self.accepted_by, Attribution):
                raise ValueError('Invalid invitation acceptance')
            from uuid import UUID
            try:
                if str(UUID(self.accepted_by.user_id)) != self.accepted_by.user_id:
                    raise ValueError('Invalid invitation acceptance')
            except (TypeError, ValueError) as error:
                raise ValueError('Invalid invitation acceptance') from error
        if self.name is not None:
            text(self.name, 'pending recipient name', 128)
            if not self.name.strip():
                raise ValueError('Enter a pending recipient name')


@dataclass(frozen=True)
class Assignment:
    """One durable recipient identity and its current case allocation."""

    assignment_id: str
    recipient_kind: str
    recipient_id: str
    case_ids: tuple[str, ...]
    created_by: Attribution
    revision: int = 1

    def __post_init__(self):
        identity(self.assignment_id)
        if self.recipient_kind not in ('account', 'pending'):
            raise ValueError('Invalid assignment recipient kind')
        if not isinstance(self.recipient_id, str):
            raise ValueError('Invalid assignment recipient identity')
        if self.recipient_kind == 'pending':
            identity(self.recipient_id)
        else:
            from uuid import UUID
            if not self.recipient_id.startswith('local:'):
                try:
                    if str(UUID(self.recipient_id)) != self.recipient_id:
                        raise ValueError('Invalid global assignment identity')
                except (TypeError, ValueError) as error:
                    raise ValueError('Invalid global assignment identity') from error
        if (not isinstance(self.case_ids, tuple) or len(self.case_ids) > MAX_CASES
                or not isinstance(self.created_by, Attribution)
                or type(self.revision) is not int or self.revision < 1):
            raise ValueError('Invalid assignment')
        for case_id in self.case_ids:
            identity(case_id)
        unique(self.case_ids, 'assignment case')


@dataclass(frozen=True)
class CaseFieldDefinition:
    field_id: str
    name: str
    kind: str
    unit: str = ''
    categories: tuple[str, ...] = ()

    def __post_init__(self):
        identity(self.field_id)
        text(self.name, 'case field name', 128)
        text(self.unit, 'case field unit', 64, empty=True)
        if self.kind not in ('category', 'scalar', 'text') or type(self.categories) is not tuple or len(self.categories) > 128:
            raise ValueError('Invalid case field type or vocabulary')
        if self.kind == 'category':
            if self.unit:
                raise ValueError('Category fields cannot have units')
            for category in self.categories:
                text(category, 'category value', 128)
            unique([v.strip().casefold() for v in self.categories], 'category value')
        elif self.categories or self.kind == 'text' and self.unit:
            raise ValueError('Only scalar fields may have units; only category fields may have a vocabulary')


@dataclass(frozen=True)
class CaseFieldValue:
    field_id: str
    value: str | float
    recorded_by: Attribution

    def __post_init__(self):
        identity(self.field_id)
        if not isinstance(self.recorded_by, Attribution):
            raise ValueError('Missing case field attribution')
        if isinstance(self.value, str):
            if len(self.value) > 262144 or '\x00' in self.value:
                raise ValueError('Case field text exceeds 262144 characters or contains NUL')
            try:
                self.value.encode('utf-8')
            except UnicodeEncodeError as error:
                raise ValueError('Case field text must be valid UTF-8') from error
        elif (type(self.value) not in (int, float) or abs(self.value) > 1e308
              or not math.isfinite(self.value)):
            raise ValueError('Invalid scalar value')


@dataclass(frozen=True)
class CaseComment:
    comment_id: str
    body: str
    recorded_by: Attribution

    def __post_init__(self):
        identity(self.comment_id)
        text(self.body, 'case comment', 8000)
        if not isinstance(self.recorded_by, Attribution):
            raise ValueError('Missing comment attribution')


@dataclass(frozen=True)
class GatherRecord:
    """Immutable lineage audit; the current visible mask is in the case checkpoint."""
    assignment_id: str
    reviewer_id: str
    case_id: str
    reviewer_mask_id: str
    target_mask_id: str
    return_revision: int
    return_sha256: str
    checkpoint_id: str
    action: str

    def __post_init__(self):
        for value in (self.assignment_id, self.case_id, self.checkpoint_id):
            identity(value)
        for value in (self.reviewer_mask_id, self.target_mask_id):
            text(value, 'segmentation lineage', 256)
        if not isinstance(self.reviewer_id, str) or not self.reviewer_id:
            raise ValueError('Missing Reviewer identity')
        digest(self.return_sha256)
        if type(self.return_revision) is not int or self.return_revision < 1:
            raise ValueError('Invalid returned case revision')
        if self.action not in ('new', 'update', 'keep_both'):
            raise ValueError('Invalid gather action')


@dataclass(frozen=True)
class ReturnReceipt:
    assignment_id: str
    reviewer_id: str
    case_id: str
    revision: int
    package_sha256: str
    checkpoint_id: str

    def __post_init__(self):
        identity(self.assignment_id)
        identity(self.case_id)
        identity(self.checkpoint_id)
        if not isinstance(self.reviewer_id, str) or not self.reviewer_id:
            raise ValueError('Missing returned Reviewer identity')
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError('Invalid return receipt revision')
        digest(self.package_sha256)


@dataclass(frozen=True)
class Definition:
    project_id: str
    name: str
    owner: Attribution
    instructions: str = ''
    labels: tuple[str, ...] = ()
    required_channels: tuple[str, ...] = ('image',)
    coverage_requirement: str = ''
    revision: int = 1
    source_policy: str = 'reference'
    completion_requirement: str = ''
    case_fields: tuple[CaseFieldDefinition, ...] = ()

    def __post_init__(self):
        identity(self.project_id)
        text(self.name, 'project name')
        text(self.instructions, 'instructions', 16000, empty=True)
        text(self.coverage_requirement, 'coverage requirement', 2000, empty=True)
        text(self.completion_requirement, 'completion requirement', 2000, empty=True)
        if (not isinstance(self.owner, Attribution) or self.revision < 1
                or type(self.revision) is not int or self.source_policy != 'reference'):
            raise ValueError('Unsupported project definition or source policy')
        for values, label in ((self.labels, 'target label'), (self.required_channels, 'required channel')):
            if not isinstance(values, tuple) or len(values) > 128:
                raise ValueError(f'Invalid {label} list')
            for value in values:
                text(value, label, 128)
            unique([v.strip().casefold() for v in values], label)
        # Empty channels allow a segmentation-only item. A channel template is
        # still checked against image bindings when one is configured.
        if (not isinstance(self.case_fields, tuple) or len(self.case_fields) > 128
                or not all(isinstance(f, CaseFieldDefinition) for f in self.case_fields)):
            raise ValueError('Invalid project case field schema')
        unique([f.field_id for f in self.case_fields], 'case field identity')
        unique([f.name.strip().casefold() for f in self.case_fields], 'case field name')


def definition_digest(definition):
    """Pin fields that give existing pixels their scientific meaning."""
    payload = {'labels': definition.labels, 'required_channels': definition.required_channels,
               'source_policy': definition.source_policy}
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Binding:
    channel_id: str
    dataset_id: str
    content_id: str
    study_id: str = ''
    series_id: str = ''

    def __post_init__(self):
        text(self.channel_id, 'channel identity', 128)
        text(self.dataset_id, 'source identity', 1024)
        digest(self.content_id)
        text(self.study_id, 'study identity', 1024, empty=True)
        text(self.series_id, 'series identity', 1024, empty=True)


@dataclass(frozen=True)
class Checkpoint:
    file_id: str
    sha256: str
    saved_by: Attribution
    notes: str = ''
    coverage: str = ''
    bindings: tuple[Binding, ...] | None = None
    fields: tuple[CaseFieldValue, ...] = ()

    def __post_init__(self):
        identity(self.file_id)
        digest(self.sha256)
        if not isinstance(self.saved_by, Attribution):
            raise ValueError('Missing checkpoint authorship')
        text(self.notes, 'case notes', 8000, empty=True)
        text(self.coverage, 'coverage declaration', 2000, empty=True)
        if self.bindings is not None:
            if not isinstance(self.bindings, tuple) or not all(isinstance(b, Binding) for b in self.bindings):
                raise ValueError('Invalid checkpoint source bindings')
            unique([b.dataset_id for b in self.bindings], 'checkpoint source binding')
            unique([b.channel_id.casefold() for b in self.bindings], 'checkpoint channel binding')
        if (not isinstance(self.fields, tuple) or len(self.fields) > 128
                or not all(isinstance(f, CaseFieldValue) for f in self.fields)):
            raise ValueError('Invalid case field values')
        unique([f.field_id for f in self.fields], 'case field value')


@dataclass(frozen=True)
class ReviewRecord:
    review_id: str
    action: str
    recorded_by: Attribution
    checkpoint_file_id: str
    note: str = ''
    requirements_confirmed: bool = False
    requirements_sha256: str | None = None

    def __post_init__(self):
        identity(self.review_id)
        identity(self.checkpoint_file_id)
        if self.action not in ('ready', 'finalized', 'return_saved',
                               'legacy_ready', 'legacy_approved', 'legacy_changes_requested'):
            raise ValueError('Invalid review action')
        if not isinstance(self.recorded_by, Attribution):
            raise ValueError('Missing review authorship')
        text(self.note, 'review note', 8000, empty=True)
        if type(self.requirements_confirmed) is not bool:
            raise ValueError('Invalid requirements confirmation')
        if self.requirements_sha256 is not None:
            digest(self.requirements_sha256)


@dataclass(frozen=True)
class Case:
    case_id: str
    name: str
    patient_id: str
    bindings: tuple[Binding, ...]
    checkpoints: tuple[Checkpoint, ...]
    definition_digest: str
    target_map_id: str = ''
    workflow_state: str = 'saved'
    reviews: tuple[ReviewRecord, ...] = ()
    reviewer_id: str | None = None
    segmentation_ids: tuple[str, ...] = ()
    fusion_pair: tuple[str, str] | None = None
    structure_compatibility: str | None = None
    comments: tuple[CaseComment, ...] = ()
    case_field_ids: tuple[str, ...] = ()
    pending_assignee_invitation_id: str | None = None

    def __post_init__(self):
        identity(self.case_id)
        if self.reviewer_id is not None:
            text(self.reviewer_id, 'reviewer identity', 128)
        if self.pending_assignee_invitation_id is not None:
            identity(self.pending_assignee_invitation_id)
        if self.reviewer_id is not None and self.pending_assignee_invitation_id is not None:
            raise ValueError('A case cannot have both an account and a pending assignee')
        if (not isinstance(self.segmentation_ids, tuple) or len(self.segmentation_ids) > 4096
                or any(not isinstance(s, str) or not s for s in self.segmentation_ids)):
            raise ValueError('Invalid segmentation objects')
        unique(self.segmentation_ids, 'segmentation object')
        digest(self.definition_digest)
        text(self.name, 'case name')
        text(self.patient_id, 'patient/group identity', 256, empty=True)
        text(self.target_map_id, 'template target identity', 1024, empty=True)
        if self.workflow_state not in ('saved', 'ready', 'finalized'):
            raise ValueError('Invalid case workflow state')
        if not isinstance(self.bindings, tuple) or len(self.bindings) > 128 or not all(isinstance(b, Binding) for b in self.bindings):
            raise ValueError('Invalid case source bindings')
        unique([b.channel_id.casefold() for b in self.bindings], 'channel binding')
        unique([b.dataset_id for b in self.bindings], 'source binding')
        if self.structure_compatibility not in (None, 'legacy_needs_structure_review'):
            raise ValueError('Invalid legacy structure compatibility')
        if self.fusion_pair is not None and (not isinstance(self.fusion_pair, tuple)
                or len(self.fusion_pair) != 2 or set(self.fusion_pair) != {b.dataset_id for b in self.bindings}):
            raise ValueError('Fusion must configure exactly its two image sources')
        if self.structure_compatibility is None:
            if len(self.bindings) > 2 or len(self.bindings) == 2 and self.fusion_pair is None:
                raise ValueError('Two images require a configured fusion; unrelated images need separate items')
            if not self.bindings and not self.segmentation_ids:
                raise ValueError('An item needs an image or a segmentation object')
        elif len(self.bindings) < 2:
            raise ValueError('Legacy structure marker requires ambiguous image bindings')
        if not isinstance(self.checkpoints, tuple) or not 1 <= len(self.checkpoints) <= 10000 or not all(isinstance(c, Checkpoint) for c in self.checkpoints):
            raise ValueError('Invalid case checkpoint list')
        unique([c.file_id for c in self.checkpoints], 'checkpoint')
        # Pre-structure-edit checkpoints used the immutable case binding table.
        # Freeze that original evidence before any current binding table changes.
        object.__setattr__(self, 'checkpoints', tuple(
            replace(cp, bindings=self.bindings) if cp.bindings is None else cp
            for cp in self.checkpoints))
        if self.current.bindings != self.bindings:
            raise ValueError('Current checkpoint source bindings disagree with case')
        if (not isinstance(self.reviews, tuple) or len(self.reviews) > 10000
                or not all(isinstance(review, ReviewRecord) for review in self.reviews)):
            raise ValueError('Invalid case review history')
        unique([review.review_id for review in self.reviews], 'review record')
        checkpoint_order = {cp.file_id: index for index, cp in enumerate(self.checkpoints)}
        if any(review.checkpoint_file_id not in checkpoint_order for review in self.reviews):
            raise ValueError('Review refers to an unknown checkpoint')
        state, checkpoint_index = 'saved', 0
        for review in self.reviews:
            new_index = checkpoint_order[review.checkpoint_file_id]
            if new_index < checkpoint_index:
                raise ValueError('Review history is out of checkpoint order')
            if new_index > checkpoint_index:
                state, checkpoint_index = 'saved', new_index
            if review.action in ('ready', 'legacy_approved'):
                if state != 'saved':
                    raise ValueError('Invalid Ready transition history')
                state = 'ready'
            elif review.action == 'finalized':
                if state not in ('saved', 'ready'):
                    raise ValueError('Invalid Finalized transition history')
                state = 'finalized'
            elif review.action == 'return_saved':
                if state not in ('ready', 'finalized'):
                    raise ValueError('Invalid Return to Saved transition history')
                state = 'saved'
        if len(self.checkpoints) - 1 > checkpoint_index:
            state = 'saved'
        if self.workflow_state != state:
            raise ValueError('Case workflow state does not match review history')
        if (not isinstance(self.comments, tuple) or len(self.comments) > 10000
                or not all(isinstance(c, CaseComment) for c in self.comments)):
            raise ValueError('Invalid case comments')
        unique([c.comment_id for c in self.comments], 'comment identity')
        if (not isinstance(self.case_field_ids, tuple) or len(self.case_field_ids) > 128):
            raise ValueError('Invalid case field assignment')
        for field_id in self.case_field_ids:
            identity(field_id)
        unique(self.case_field_ids, 'case field assignment')

    @property
    def current(self):
        return self.checkpoints[-1]

    @property
    def status(self):
        return self.workflow_state.title()

    @property
    def reviewers(self):
        """Compatibility for the existing assignment presenter until BATCH-B."""
        return (self.reviewer_id,) if self.reviewer_id else ()


@dataclass(frozen=True)
class Catalogue:
    definition: Definition
    cases: tuple[Case, ...] = ()
    resume_case_id: str | None = None
    revision: int = 1
    members: tuple[Member, ...] = ()
    identity_migrations: tuple[IdentityMigration, ...] = ()
    invitations: tuple[PendingInvitation, ...] = ()
    assignments: tuple[Assignment, ...] = ()
    gathers: tuple[GatherRecord, ...] = ()
    return_receipts: tuple[ReturnReceipt, ...] = ()

    def __post_init__(self):
        if not isinstance(self.definition, Definition) or type(self.revision) is not int or self.revision < 1:
            raise ValueError('Invalid catalogue revision')
        if (not isinstance(self.members, tuple) or len(self.members) > 1000
                or not all(isinstance(member, Member) for member in self.members)):
            raise ValueError('Invalid project members')
        unique([self.definition.owner.user_id] + [m.user.user_id for m in self.members], 'project member')
        if (not isinstance(self.identity_migrations, tuple) or len(self.identity_migrations) > 1000
                or not all(isinstance(item, IdentityMigration) for item in self.identity_migrations)):
            raise ValueError('Invalid project identity migration evidence')
        unique([item.source.user_id for item in self.identity_migrations], 'legacy migration source')
        if (not isinstance(self.invitations, tuple) or len(self.invitations) > 1000
                or not all(isinstance(item, PendingInvitation) for item in self.invitations)):
            raise ValueError('Invalid project invitations')
        unique([item.invitation_id for item in self.invitations], 'project invitation')
        unique([item.email for item in self.invitations if item.accepted_by is None], 'pending invitation email')
        if (not isinstance(self.assignments, tuple) or len(self.assignments) > 2001
                or not all(isinstance(item, Assignment) for item in self.assignments)):
            raise ValueError('Invalid project assignments')
        unique([item.assignment_id for item in self.assignments], 'assignment identity')
        if (not isinstance(self.gathers, tuple) or len(self.gathers) > 100000
                or not all(isinstance(item, GatherRecord) for item in self.gathers)):
            raise ValueError('Invalid gathered return history')
        unique([(g.assignment_id, g.reviewer_id, g.case_id, g.reviewer_mask_id, g.return_revision)
                for g in self.gathers], 'gathered Reviewer revision')
        if (not isinstance(self.return_receipts, tuple) or len(self.return_receipts) > 100000
                or not all(isinstance(item, ReturnReceipt) for item in self.return_receipts)):
            raise ValueError('Invalid return receipts')
        unique([(r.assignment_id, r.reviewer_id, r.case_id, r.revision)
                for r in self.return_receipts], 'returned case revision')
        unique([(item.recipient_kind, item.recipient_id) for item in self.assignments],
               'assignment recipient')
        pending_ids = {item.invitation_id for item in self.invitations if item.accepted_by is None}
        roles = {m.user.user_id: set(m.roles) for m in self.members}
        roles[self.definition.owner.user_id] = {'administrator'}
        if not isinstance(self.cases, tuple) or len(self.cases) > MAX_CASES or not all(isinstance(c, Case) for c in self.cases):
            raise ValueError('Invalid case list')
        unique([c.case_id for c in self.cases], 'case identity')
        case_ids = {case.case_id for case in self.cases}
        if (any(g.case_id not in case_ids for g in self.gathers)
                or any(r.case_id not in case_ids for r in self.return_receipts)):
            raise ValueError('Gathered return references an unknown case')
        allocated_by_case = {}
        for assignment in self.assignments:
            if not set(assignment.case_ids) <= case_ids:
                raise ValueError('Assignment references an unknown case')
            if assignment.case_ids and (assignment.recipient_id not in
                    (roles if assignment.recipient_kind == 'account' else pending_ids)):
                raise ValueError('Assignment recipient is no longer eligible')
            for case_id in assignment.case_ids:
                allocated_by_case.setdefault(case_id, []).append(assignment)
        # Display names are not identities; case_id and source content are.
        # A repeated original source cannot silently become a second case.
        unique([b.content_id for c in self.cases for b in c.bindings], 'source content binding')
        for case in self.cases:
            schema = {f.field_id: f for f in self.definition.case_fields}
            if not set(case.case_field_ids) <= set(schema):
                raise ValueError('Case field assignment has no project definition')
            for checkpoint in case.checkpoints:
                for field_value in checkpoint.fields:
                    if field_value.field_id not in case.case_field_ids:
                        raise ValueError('Case field value is not assigned to this case')
                    field = schema.get(field_value.field_id)
                    if field is None:
                        raise ValueError('Case field value has no project schema')
                    if (field.kind == 'category' and (not isinstance(field_value.value, str)
                            or field_value.value not in field.categories) or
                            field.kind == 'scalar' and type(field_value.value) not in (int, float) or
                            field.kind == 'text' and not isinstance(field_value.value, str)):
                        raise ValueError('Case field value does not match project schema')
            if case.reviewer_id is not None and case.reviewer_id not in roles:
                raise ValueError('Assignment requires a project member or owner')
            if (case.pending_assignee_invitation_id is not None
                    and case.pending_assignee_invitation_id not in pending_ids):
                raise ValueError('Pending assignment requires an active invitation')
            allocated = allocated_by_case.get(case.case_id, ())
            # Singular fields are compatibility projections, never allocation owners.
            expected_account = (allocated[0].recipient_id if len(allocated) == 1
                                and allocated[0].recipient_kind == 'account' else None)
            expected_pending = (allocated[0].recipient_id if len(allocated) == 1
                                and allocated[0].recipient_kind == 'pending' else None)
            if (case.reviewer_id, case.pending_assignee_invitation_id) != (
                    expected_account, expected_pending):
                raise ValueError('Singular assignment projection disagrees with allocations')
            if case.definition_digest != definition_digest(self.definition):
                raise ValueError('Project definition changed; existing case targets cannot be reinterpreted')
            if case.bindings and not set(self.definition.required_channels) <= {b.channel_id for b in case.bindings}:
                raise ValueError('Case is missing a required image channel')
        if self.resume_case_id is not None and self.resume_case_id not in {c.case_id for c in self.cases}:
            raise ValueError('Resume points to an unknown case')

    def case(self, case_id):
        case = next((c for c in self.cases if c.case_id == case_id), None)
        if case is None:
            raise ValueError('Unknown case')
        return case

    def assignment_for(self, recipient_kind, recipient_id):
        return next((item for item in self.assignments if
                     (item.recipient_kind, item.recipient_id) == (recipient_kind, recipient_id)), None)

    @cached_property
    def _assignments_by_case(self):
        indexed = {}
        for item in self.assignments:
            for case_id in item.case_ids:
                indexed.setdefault(case_id, []).append(item)
        return {case_id: tuple(items) for case_id, items in indexed.items()}

    def assignments_for_case(self, case_id):
        return self._assignments_by_case.get(case_id, ())

    def assignee_labels(self, case_id):
        people = []
        for item in self.assignments_for_case(case_id):
            if item.recipient_kind == 'pending':
                invitation = next((i for i in self.invitations
                    if i.invitation_id == item.recipient_id), None)
                label = (invitation.name or invitation.email) if invitation else 'Pending recipient'
                people.append(label + ' (invited)')
            else:
                member = next((m for m in self.members
                    if m.user.user_id == item.recipient_id), None)
                label = (self.definition.owner.display_name if
                    item.recipient_id == self.definition.owner.user_id else
                    member.user.username if member else 'Former member')
                people.append(label)
        return tuple(people)

    def assignee_summary(self, case_id):
        people = self.assignee_labels(case_id)
        if not people:
            return '—'
        return ', '.join(people[:2]) + (f' +{len(people) - 2}' if len(people) > 2 else '')


def with_allocations(catalogue, assignments, *, cases=None, members=None, invitations=None,
                     definition=None, identity_migrations=None, resume_case_id=_UNCHANGED):
    """Build one validated catalogue; singular fields are derived for old readers."""
    assignments = tuple(assignments)
    source_cases = catalogue.cases if cases is None else tuple(cases)
    by_case = {}
    for assignment in assignments:
        for case_id in assignment.case_ids:
            by_case.setdefault(case_id, []).append(assignment)
    projected = []
    for case in source_cases:
        current = by_case.get(case.case_id, ())
        only = current[0] if len(current) == 1 else None
        projected.append(replace(case,
            reviewer_id=(only.recipient_id if only and only.recipient_kind == 'account' else None),
            pending_assignee_invitation_id=(only.recipient_id if only and only.recipient_kind == 'pending' else None)))
    return replace(catalogue, assignments=assignments, cases=tuple(projected),
        members=catalogue.members if members is None else tuple(members),
        invitations=catalogue.invitations if invitations is None else tuple(invitations),
        definition=catalogue.definition if definition is None else definition,
        identity_migrations=(catalogue.identity_migrations if identity_migrations is None
                             else tuple(identity_migrations)),
        resume_case_id=(catalogue.resume_case_id if resume_case_id is _UNCHANGED else resume_case_id),
        revision=catalogue.revision + 1)


def with_accepted_invitation(catalogue, invitation_id, user):
    """Plan a claim after the caller proves the recipient; no IO or session changes."""
    if not isinstance(user, UserIdentity):
        raise ValueError('A verified recipient account is required')
    invitation = next((i for i in catalogue.invitations
        if i.invitation_id == invitation_id and i.accepted_by is None), None)
    if invitation is None:
        raise ValueError('This invitation is no longer pending')
    accepted = replace(invitation, accepted_by=Attribution.capture(user))
    member = next((m for m in catalogue.members if m.user.user_id == user.user_id), None)
    if (catalogue.definition.owner.user_id == user.user_id
            or member is not None and member.roles != (invitation.role,)):
        raise ValueError('The verified account has a different project role; resolve the team conflict first')
    if catalogue.assignment_for('account', user.user_id) is not None:
        raise ValueError('The verified account already has a separate assignment. '
                         'Its history cannot be merged automatically with this invitation.')
    assignments = tuple(replace(a, recipient_kind='account', recipient_id=user.user_id,
                                revision=a.revision + 1)
        if (a.recipient_kind, a.recipient_id) == ('pending', invitation_id) else a
        for a in catalogue.assignments)
    return with_allocations(catalogue, assignments,
        members=catalogue.members if member else (*catalogue.members, Member(user, (invitation.role,))),
        invitations=tuple(accepted if i.invitation_id == invitation_id else i
                          for i in catalogue.invitations))


def encode(catalogue):
    payload = {'format': FORMAT, 'schema_version': SCHEMA_VERSION, **asdict(catalogue)}
    raw = (json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + '\n').encode('utf-8')
    if len(raw) > MAX_JSON:
        raise ValueError('Batch catalogue exceeds the 16 MiB limit')
    return raw


def _object(pairs):
    unique([k for k, _ in pairs], 'JSON key')
    return dict(pairs)


def decode(raw):
    if len(raw) > MAX_JSON:
        raise ValueError('Batch catalogue exceeds the 16 MiB limit')
    try:
        p = json.loads(raw, object_pairs_hook=_object)
        version = p.pop('schema_version')
        if p.pop('format') != FORMAT or type(version) is not int or version not in range(1, SCHEMA_VERSION + 1):
            raise ValueError('Unsupported Batch Workspace format/version; file was not modified')
        d = p.pop('definition')
        d['owner'] = attribution_from_dict(d['owner'])
        d['labels'], d['required_channels'] = tuple(d['labels']), tuple(d['required_channels'])
        if version >= 6:
            d['case_fields'] = tuple(CaseFieldDefinition(**{**f, 'categories': tuple(f['categories'])})
                                     for f in d['case_fields'])
        elif d.pop('case_fields', ()):
            raise ValueError('Legacy project cannot declare case fields')
        if version < 3 and ('members' in p or any('annotators' in c or 'reviewers' in c for c in p['cases'])):
            raise ValueError('Legacy catalogue cannot declare project permissions')
        members = p.get('members', ())
        if any(not isinstance(m, dict) or set(m) != {'user', 'roles'} for m in members):
            raise ValueError('Invalid project member fields')
        if version < 4:
            # Annotation-only profiles had no unambiguous Reviewer authority.
            p['members'] = tuple(Member(UserIdentity(**m['user']),
                ('administrator',) if 'administrator' in m['roles'] else ('reviewer',))
                for m in members if 'administrator' in m['roles'] or 'reviewer' in m['roles'])
        else:
            p['members'] = tuple(Member(UserIdentity(**m['user']), tuple(m['roles'])) for m in members)
        if version >= 8:
            p['identity_migrations'] = tuple(IdentityMigration(
                source=UserIdentity(**item['source']), target=UserIdentity(**item['target']),
                performed_by=attribution_from_dict(item['performed_by']),
                previous_owner=(attribution_from_dict(item['previous_owner'])
                                if item['previous_owner'] is not None else None),
                previous_role=item['previous_role'],
                assigned_case_ids=tuple(item['assigned_case_ids']))
                for item in p['identity_migrations'])
        else:
            if p.pop('identity_migrations', ()):
                raise ValueError('Legacy catalogue cannot claim identity migrations')
            p['identity_migrations'] = ()
        if version >= 9:
            p['invitations'] = tuple(PendingInvitation(
                invitation_id=item['invitation_id'], email=item['email'], role=item['role'],
                created_by=attribution_from_dict(item['created_by']),
                accepted_by=(attribution_from_dict(item['accepted_by'])
                             if item['accepted_by'] is not None else None),
                name=item.get('name') if version >= 11 else None)
                for item in p['invitations'])
        else:
            if p.pop('invitations', ()):
                raise ValueError('Legacy catalogue cannot claim invitations')
            p['invitations'] = ()
        if version >= 11:
            p['assignments'] = tuple(Assignment(
                assignment_id=item['assignment_id'], recipient_kind=item['recipient_kind'],
                recipient_id=item['recipient_id'], case_ids=tuple(item['case_ids']),
                created_by=attribution_from_dict(item['created_by']), revision=item['revision'])
                for item in p['assignments'])
        elif p.pop('assignments', ()):
            raise ValueError('Legacy catalogue cannot claim assignments')
        if version >= 12:
            p['gathers'] = tuple(GatherRecord(**item) for item in p['gathers'])
            p['return_receipts'] = tuple(ReturnReceipt(**item) for item in p['return_receipts'])
        elif p.pop('gathers', ()):
            raise ValueError('Legacy catalogue cannot claim gathered returns')
        else:
            p['gathers'] = ()
        if version < 12:
            if p.pop('return_receipts', ()):
                raise ValueError('Legacy catalogue cannot claim return receipts')
            p['return_receipts'] = ()
        cases = []
        for case in p.pop('cases'):
            if version < 10:
                if case.pop('pending_assignee_invitation_id', None) is not None:
                    raise ValueError('Legacy case cannot claim a pending assignment')
                case['pending_assignee_invitation_id'] = None
            case['bindings'] = tuple(Binding(**b) for b in case['bindings'])
            if version >= 4:
                case['segmentation_ids'] = tuple(case['segmentation_ids'])
                if case['fusion_pair'] is not None:
                    case['fusion_pair'] = tuple(case['fusion_pair'])
            checkpoints = []
            for cp in case['checkpoints']:
                cp['saved_by'] = attribution_from_dict(cp['saved_by'])
                if version >= 6:
                    cp['fields'] = tuple(CaseFieldValue(**{**v, 'recorded_by': attribution_from_dict(v['recorded_by'])})
                                         for v in cp['fields'])
                elif cp.pop('fields', ()):
                    raise ValueError('Legacy checkpoint cannot declare case fields')
                if version >= 5:
                    cp['bindings'] = tuple(Binding(**b) for b in cp['bindings'])
                else:
                    if 'bindings' in cp and cp['bindings'] is not None and tuple(Binding(**b) for b in cp['bindings']) != case['bindings']:
                        raise ValueError('Legacy checkpoint cannot declare changed source bindings')
                    cp['bindings'] = case['bindings']
                checkpoints.append(Checkpoint(**cp))
            case['checkpoints'] = tuple(checkpoints)
            reviews = []
            for review in case.get('reviews', ()):
                review['recorded_by'] = attribution_from_dict(review['recorded_by'])
                if version < 4:
                    review['action'] = {'ready': 'legacy_ready', 'approved': 'legacy_approved',
                                        'changes_requested': 'legacy_changes_requested'}[review['action']]
                reviews.append(ReviewRecord(**review))
            case['reviews'] = tuple(reviews)
            if version >= 6:
                case['comments'] = tuple(CaseComment(**{**c, 'recorded_by': attribution_from_dict(c['recorded_by'])})
                                         for c in case['comments'])
            elif case.pop('comments', ()):
                raise ValueError('Legacy case cannot declare comments')
            if version >= 7:
                case['case_field_ids'] = tuple(case['case_field_ids'])
            else:
                if case.pop('case_field_ids', ()):
                    raise ValueError('Legacy case cannot declare field assignments')
                # Schema 6 showed every project field under every existing case.
                # Preserve that visible association exactly on migration.
                case['case_field_ids'] = tuple(f.field_id for f in d.get('case_fields', ()))
            if version == 1:
                case['definition_digest'] = definition_digest(Definition(**d))
            if version < 4:
                old_state = case.pop('workflow_state', 'registered')
                case['workflow_state'] = 'ready' if old_state == 'approved' else 'saved'
                old_annotators = set(case.pop('annotators', ()))
                old_reviewers = case.pop('reviewers', ())
                eligible = {m.user.user_id for m in p['members'] if m.roles == ('reviewer',)}
                assigned = tuple(uid for uid in old_reviewers if uid in eligible and uid in old_annotators)
                case['reviewer_id'] = assigned[0] if len(assigned) == 1 else None
                case['structure_compatibility'] = ('legacy_needs_structure_review'
                    if len(case['bindings']) > 1 else None)
                case['segmentation_ids'] = ()  # historical masks remain in immutable checkpoints
                case['fusion_pair'] = None  # never invent an old image relationship
                # A legacy Approved status may predate its review record in schema 1/2;
                # preserve the exact checkpoint and supply an attributed migration
                # record only when the raw state explicitly proved approval.
                if old_state == 'approved' and not any(r.action == 'legacy_approved'
                        and r.checkpoint_file_id == checkpoints[-1].file_id for r in reviews):
                    migration_id = sha256((case['case_id'] + checkpoints[-1].file_id
                        + 'legacy-approved').encode()).hexdigest()[:32]
                    reviews.append(ReviewRecord(migration_id, 'legacy_approved',
                        LEGACY_ATTRIBUTION, checkpoints[-1].file_id,
                        'Migrated explicit legacy approval; approving identity is unknown'))
                    case['reviews'] = tuple(reviews)
            cases.append(Case(**case))
        if version < 11:
            # IDs are deterministic: opening an old catalogue never changes it, and
            # the first atomic publication preserves the same recipient identity.
            grouped = {}
            for case in cases:
                kind, recipient_id = (('account', case.reviewer_id) if case.reviewer_id
                    else ('pending', case.pending_assignee_invitation_id))
                if recipient_id is not None:
                    grouped.setdefault((kind, recipient_id), []).append(case.case_id)
            p['assignments'] = tuple(Assignment(
                sha256((d['project_id'] + ':' + kind + ':' + recipient_id).encode()).hexdigest()[:32],
                kind, recipient_id, tuple(ids), d['owner'])
                for (kind, recipient_id), ids in grouped.items())
        return Catalogue(Definition(**d), tuple(cases), **p)
    except (KeyError, TypeError, AttributeError, StopIteration, UnicodeError) as error:
        raise ValueError('Malformed Batch Workspace catalogue') from error
