"""Saved Batch segmentation/label selection; no live viewer or array ownership."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SavedLabel:
    name: str
    value: int

    def __post_init__(self):
        if (type(self.name) is not str or not self.name.strip() or len(self.name) > 256
                or '\x00' in self.name
                or type(self.value) is not int or not -(2**63) <= self.value < 2**64
                or self.value == 0):
            raise ValueError('Invalid saved statistics label identity')


@dataclass(frozen=True)
class SavedCaseSelection:
    case_id: str
    segmentation_id: str
    labels: tuple[SavedLabel, ...]

    def __post_init__(self):
        from piriview.batch.models import identity
        identity(self.case_id)
        if (type(self.segmentation_id) is not str or not self.segmentation_id.strip()
                or len(self.segmentation_id) > 1024 or '\x00' in self.segmentation_id
                or type(self.labels) is not tuple or not 1 <= len(self.labels) <= 128
                or any(not isinstance(label, SavedLabel) for label in self.labels)
                or len({label.name for label in self.labels}) != len(self.labels)
                or len({label.value for label in self.labels}) != len(self.labels)):
            raise ValueError('Invalid saved statistics case selection')


@dataclass(frozen=True)
class CaseChoice:
    case_id: str
    case_name: str
    segmentations: tuple
    selected_id: str | None


@dataclass(frozen=True)
class LabelAvailability:
    name: str
    available: int
    total: int


def discover(store, case_ids, explicit=None):
    """Read exact saved outlines and apply only explicit or unique selection rules."""
    if not 1 <= len(case_ids) <= 128 or len(set(case_ids)) != len(case_ids):
        raise ValueError('Select 1–128 distinct Batch cases')
    explicit = explicit or {}
    if type(explicit) is not dict or not set(explicit) <= set(case_ids):
        raise ValueError('Explicit segmentation selection belongs to another case')
    result = []
    for case_id in case_ids:
        case = store.catalogue.case(case_id)
        segmentations = store.case_outline(case_id).segmentations
        if len(segmentations) > 256 or any(len(item.labels) > 128 for item in segmentations):
            raise ValueError(case.name + ': saved segmentation selection exceeds supported limits')
        ids = {item.segmentation_id for item in segmentations}
        if len(ids) != len(segmentations):
            raise ValueError(case.name + ': duplicate saved segmentation identity')
        if case_id in explicit:
            selected = explicit[case_id]
            if selected not in ids:
                raise ValueError(case.name + ': checked segmentation is missing from the saved checkpoint')
        elif case.target_map_id in ids:
            selected = case.target_map_id
        elif len(segmentations) == 1:
            selected = segmentations[0].segmentation_id
        else:
            selected = None
        result.append(CaseChoice(case_id, case.name, segmentations, selected))
    return tuple(result)


def label_options(choices, mapping):
    """Group exact, unique recorded names; show availability across all cases."""
    names = {}
    for choice in choices:
        selected = next((item for item in choice.segmentations
                         if item.segmentation_id == mapping.get(choice.case_id)), None)
        if selected is None:
            continue
        own = set()
        for label in selected.labels:
            SavedLabel(label.name, label.value)
            if label.name in own:
                raise ValueError(choice.case_name + ': duplicate label name in selected segmentation: ' + label.name)
            own.add(label.name)
        for name in own:
            names[name] = names.get(name, 0) + 1
    return tuple(LabelAvailability(name, count, len(choices)) for name, count in sorted(names.items()))


def freeze_choices(choices, mapping, labels):
    """Bind each case's selected names to its exact saved values before publication.

    A tuple retains the original shared-label contract for existing callers and
    schema-2 jobs. A mapping represents independent choices for new jobs.
    """
    if type(labels) is dict:
        if set(labels) != {choice.case_id for choice in choices}:
            raise ValueError('Choose labels for every selected case')
        per_case = labels
    elif type(labels) is tuple:
        per_case = {choice.case_id: labels for choice in choices}
    else:
        raise ValueError('Select distinct saved labels')
    if any(type(names) is not tuple or not 1 <= len(names) <= 128
           or len(set(names)) != len(names) for names in per_case.values()):
        raise ValueError('Select distinct saved labels for every case')
    if set(mapping) != {choice.case_id for choice in choices}:
        raise ValueError('Choose a saved segmentation for every selected case')
    result = []
    for choice in choices:
        segment = next((item for item in choice.segmentations
                        if item.segmentation_id == mapping[choice.case_id]), None)
        if segment is None:
            raise ValueError(choice.case_name + ': choose a saved segmentation before running Statistics')
        by_name = {}
        for label in segment.labels:
            if label.name in by_name:
                raise ValueError(choice.case_name + ': duplicate label name in selected segmentation: ' + label.name)
            by_name[label.name] = SavedLabel(label.name, label.value)
        names = per_case[choice.case_id]
        missing = tuple(name for name in names if name not in by_name)
        if missing:
            raise ValueError(choice.case_name + ': selected label missing from saved segmentation: ' + ', '.join(missing))
        result.append(SavedCaseSelection(choice.case_id, segment.segmentation_id,
                                         tuple(by_name[name] for name in names)))
    return tuple(result)


def freeze_multi_choices(choices, mapping, labels):
    """Freeze independently checked labels in every saved segmentation of each case."""
    if set(mapping) != {choice.case_id for choice in choices}:
        raise ValueError('Choose saved labels for every selected case')
    result = []
    for choice in choices:
        selected_ids = mapping[choice.case_id]
        if type(selected_ids) not in (set, frozenset) or not selected_ids:
            raise ValueError(choice.case_name + ': check at least one saved segmentation')
        if len(selected_ids) > 256:
            raise ValueError('Too many selected segmentations')
        found = set()
        for segment in choice.segmentations:
            if segment.segmentation_id not in selected_ids:
                continue
            found.add(segment.segmentation_id)
            names = labels.get((choice.case_id, segment.segmentation_id), ())
            if not names:
                continue
            if len(names) > 128 or len(set(names)) != len(names):
                raise ValueError('Select distinct saved labels per segmentation')
            by_name = {}
            for label in segment.labels:
                if label.name in by_name:
                    raise ValueError(choice.case_name + ': duplicate label name in selected segmentation')
                by_name[label.name] = SavedLabel(label.name, label.value)
            if not set(names) <= by_name.keys():
                raise ValueError(choice.case_name + ': selected label missing from saved segmentation')
            result.append(SavedCaseSelection(choice.case_id, segment.segmentation_id,
                                             tuple(by_name[label.name] for label in segment.labels
                                                   if label.name in names)))
        if found != selected_ids:
            raise ValueError(choice.case_name + ': selected saved segmentation is missing')
        if not any(row.case_id == choice.case_id for row in result):
            raise ValueError(choice.case_name + ': check at least one recorded label')
    if len(result) > 256:
        raise ValueError('At most 256 segmentation selections per run')
    return tuple(result)
