"""Deterministic module-balanced partition of the complete pytest collection.

Every worker collects the same suite. The manifest proves that every node belongs
exactly once to one worker; new modules join automatically. Module ordering and
fixtures are preserved. Estimates affect balance only, never inclusion.
"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import pytest


def partition(nodeids, count, timings):
    if count < 1:
        raise ValueError('Shard count must be positive')
    if len(set(nodeids)) != len(nodeids):
        raise ValueError('Duplicate collected test IDs')
    modules = defaultdict(list)
    for node in nodeids:
        modules[node.split('::', 1)[0]].append(node)
    weights = {module: max(float(timings.get(module, len(nodes) * .5)), .01)
               for module, nodes in modules.items()}
    loads = [0.] * count
    assigned = {}
    for module in sorted(modules, key=lambda m: (-weights[m], m)):
        shard = min(range(count), key=lambda i: (loads[i], i))
        assigned[module] = shard
        loads[shard] += weights[module]
    groups = [[node for node in nodeids if assigned[node.split('::', 1)[0]] == i]
              for i in range(count)]
    assert sorted(node for group in groups for node in group) == sorted(nodeids)
    return groups, loads


def pytest_addoption(parser):
    parser.addoption('--ci-shard', help='Zero-based index/count, e.g. 0/8')
    parser.addoption('--ci-plan', default='artifacts/collection.json')


def pytest_collection_modifyitems(config, items):
    option = config.getoption('--ci-shard')
    if not option:
        return
    try:
        index, count = map(int, option.split('/'))
        if not 0 <= index < count:
            raise ValueError
    except ValueError:
        raise pytest.UsageError('--ci-shard must be index/count with 0 <= index < count')
    nodeids = [item.nodeid for item in items]
    timings = json.loads(Path(__file__).with_name('ci_timings.json').read_text())['modules']
    groups, loads = partition(nodeids, count, timings)
    if not all(groups):
        raise pytest.UsageError('Empty CI shard: reduce the number of shards')
    digest = hashlib.sha256(json.dumps(groups, separators=(',', ':')).encode()).hexdigest()
    plan = dict(total=len(items), counts=list(map(len, groups)), estimated_seconds=loads,
                digest=digest, shard=index, nodeids=groups)
    path = Path(config.getoption('--ci-plan'))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, indent=2), encoding='utf-8')
    reporter = config.pluginmanager.get_plugin('terminalreporter')
    if reporter:
        reporter.write_line('CI collection: ' + json.dumps({k:v for k,v in plan.items() if k != 'nodeids'}))
    selected = set(groups[index])
    deselected = [item for item in items if item.nodeid not in selected]
    items[:] = [item for item in items if item.nodeid in selected]
    config.hook.pytest_deselected(items=deselected)
