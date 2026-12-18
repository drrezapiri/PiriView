"""Coverage and conservative CI change classification are invariants."""
import importlib.util
from pathlib import Path
import pytest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / 'tools' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('count', [1, 2, 8])
def test_partition_complete_disjoint_deterministic_and_balanced(count):
    partition = load('ci_shard').partition
    nodes = [f'tests/test_{module:02}.py::test_{case}' for module in range(32) for case in range(3)]
    timings = {f'tests/test_{i:02}.py': float(i+1) for i in range(32)}
    groups, loads = partition(nodes, count, timings)
    assert sorted(node for group in groups for node in group) == sorted(nodes)
    assert len({node for group in groups for node in group}) == len(nodes)
    assert groups == partition(nodes, count, timings)[0]
    assert max(loads)-min(loads) <= max(timings.values())
    new = 'tests/test_new.py::test_new'
    assert sum(new in group for group in partition(nodes+[new], count, timings)[0]) == 1


def test_duplicate_collection_is_rejected():
    with pytest.raises(ValueError, match='Duplicate'):
        load('ci_shard').partition(['a::test', 'a::test'], 2, {})


@pytest.mark.parametrize('paths', [['README.md'], ['src/piriview/main.py'], [], None])
@pytest.mark.parametrize('event', ['push', 'pull_request', 'workflow_dispatch'])
def test_all_changes_run_tests(event, paths):
    assert load('ci_changes').needs_tests(event, 'refs/heads/main', paths)
