"""Synthetic Smart 3D session timings. Run each case in a fresh process for peak RSS."""
import argparse
import cProfile
from dataclasses import replace
import hashlib
import json
import pstats
from pathlib import Path
import subprocess
import sys
from threading import Event, Timer
from time import perf_counter

import numpy as np

from benchmark_smart_seed import memory_bytes
from piriview.segmentation.effects import EffectCancelled, EffectRequest, calculate_effect
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.seed_preview import PreviewSeed
from piriview.segmentation.smart_seed import SmartSeedOptions


def make_request(args):
    shape = tuple(args.shape)
    seed = tuple(n // 2 for n in shape)
    image = np.empty(shape, dtype=np.float32)
    # Slab-wise fixture generation avoids inflating the process high-water mark.
    y, x = np.ogrid[:shape[1], :shape[2]]
    dy, dx = y - seed[1], x - seed[2]
    for z in range(shape[0]):
        dz = z - seed[0]
        tissue = 50 + (z + y + x) % 3
        if args.target == 'attached':
            node = (dz / 5)**2 + (dy / 11)**2 + (dx / 9)**2 <= 1
            vessel = (dz**2 + dy**2 <= 4) & (dx > 0)
            tissue = np.where(node | vessel, tissue, 0)
        image[z] = tissue
    spacing = (0.8, 0.8, 2.5)
    mask = LabelMap('synthetic', '', 'Benchmark', np.zeros(shape, np.int64),
                    np.diag([*spacing, 1.]), 'synthetic', (SegmentLabel(1, 'Node', (255, 0, 0)),), '')
    points = [seed]
    for offset in range(32):
        if len(points) == args.seeds:
            break
        # Distinct voxels in the interior of the node, ordered deterministically.
        point = (seed[0], seed[1] + offset // 8 - 2, seed[2] + offset % 8 - 4)
        if point != seed:
            points.append(point)
    for point in points:
        image[point] = 50.
    options = SmartSeedOptions(args.adaptive, args.compact,
                               sampling_diameter_mm=4. if args.adaptive else None,
                               seeds=tuple(PreviewSeed(p) for p in points))
    return EffectRequest(mask, 1, image, np.eye(4), (), (47., 55.), False, Event(), 256 * 1024**2,
                         kind='seeded3d', seed=seed, connectivity=args.connectivity,
                         max_volume_ml=args.cap, min_contacts=args.contacts, smart_seed=options)


def stage_times(profile):
    stats = pstats.Stats(profile)
    # Inclusive times overlap. Heap pops count visited voxels across all seeds.
    stages = {}
    visited = 0
    for (_, _, name), (_, calls, _, cumulative, _) in stats.stats.items():
        if 'heappop' in name:
            visited += calls
        if name in {'_grow_sparse_3d', 'eligible_at', 'sample_seed', 'calculate_smart_seed',
                    'changes_from_indices', 'shared_prior', 'result_from_changes'}:
            stages[name] = {'calls': calls, 'seconds': round(cumulative, 6)}
    return dict(stages=stages, visited_voxels=visited)


def run_matrix(profile_all):
    # Each row starts a new process, including the cancellation and profiler rows.
    cases = {
        'small-node': '--shape 32 40 48 --target attached --adaptive --cap 4',
        'compact-session': '--shape 64 80 96 --adaptive --compact --connectivity 26 --seeds 3 --session',
        'manual-compact': '--shape 64 80 96 --compact --seeds 8 --connectivity 6',
        'many-seeds': '--shape 64 80 96 --adaptive --seeds 32 --target attached',
        'small-cap': '--shape 96 128 128 --target connected --cap 16',
        'large-cap': '--shape 96 128 128 --target connected --cap 320',
        'million-changes': '--shape 112 128 144 --target connected --cap 1600',
        '26-neighbours': '--shape 96 128 128 --target connected --cap 160 --connectivity 26',
        'minimum-contacts': '--shape 64 80 96 --target connected --cap 16 --contacts 4',
        'large-source-node': '--shape 128 256 256 --target attached --seeds 3 --adaptive',
        'repeat-and-edit': '--shape 64 80 96 --target connected --cap 16 --session',
        'cancel': '--shape 112 128 144 --target connected --cap 1600 --cancel-ms 150',
        'profile-free': '--shape 64 80 96 --target connected --cap 16 --profile',
        'profile-compact': '--shape 64 80 96 --target attached --adaptive --compact --seeds 3 --profile',
    }
    for name, arguments in cases.items():
        command = [sys.executable, str(Path(__file__).resolve()), *arguments.split()]
        if profile_all and "--profile" not in command:
            command.append("--profile")
        output = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
        for line in output.stdout.splitlines():
            print(json.dumps({'case': name, **json.loads(line)}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--matrix', action='store_true', help='Run the reproducible fresh-process comparison matrix')
    parser.add_argument('--shape', nargs=3, type=int, default=(64, 80, 96))
    parser.add_argument('--target', choices=('attached', 'connected'), default='attached')
    parser.add_argument('--seeds', type=int, choices=range(1, 33), default=1)
    parser.add_argument('--connectivity', type=int, choices=(6, 26), default=6)
    parser.add_argument('--contacts', type=int, default=1)
    parser.add_argument('--cap', type=float, default=100.)
    parser.add_argument('--adaptive', action='store_true')
    parser.add_argument('--compact', action='store_true')
    parser.add_argument('--profile', action='store_true', help='Separate instrumented run for visited count and stages')
    parser.add_argument('--session', action='store_true', help='Repeat preview, then narrow the first threshold')
    parser.add_argument('--cancel-ms', type=float)
    args = parser.parse_args()
    if args.matrix:
        run_matrix(args.profile)
        return
    if min(args.shape) < 24:
        parser.error('each dimension must be at least 24')
    request = make_request(args)
    phases = ['initial', 'repeat', 'threshold'] if args.session else ['initial']
    for phase in phases:
        if phase == 'threshold':
            if args.adaptive:
                seeds = request.smart_seed.seeds
                options = replace(request.smart_seed, seeds=(replace(seeds[0], correction=(50., 51.)), *seeds[1:]))
                request = replace(request, smart_seed=options)
            else:
                request = replace(request, threshold=(50., 51.))
        baseline, _ = memory_bytes()
        event_at = []
        def cancel():
            event_at.append(perf_counter())
            request.cancel_event.set()
        timer = Timer(args.cancel_ms / 1000, cancel) if args.cancel_ms is not None else None
        profile = cProfile.Profile() if args.profile else None
        if timer:
            timer.start()
        start = perf_counter()
        if profile:
            profile.enable()
        try:
            result = calculate_effect(request)
            end = perf_counter()
        except EffectCancelled:
            end = perf_counter()
            print(json.dumps(dict(phase=phase, cancelled=True, seconds=end-start,
                                  acknowledgement_ms=1000*(end-event_at[0]))), flush=True)
            return
        finally:
            if profile:
                profile.disable()
            if timer:
                timer.cancel()
                timer.join()
        elapsed = end - start
        _, peak = memory_bytes()
        print(json.dumps(dict(phase=phase, seconds=elapsed, changed=len(result.indices),
                              voxels_per_s=len(result.indices)/elapsed, capped=result.capped,
                              baseline_rss=baseline, peak_rss=peak,
                              mask_sha256=hashlib.sha256(memoryview(result.values).cast('B')).hexdigest(),
                              **(stage_times(profile) if profile else {}))), flush=True)
        del result


if __name__ == '__main__':
    main()
