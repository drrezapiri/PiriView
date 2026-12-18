"""Synthetic CPU-only benchmark; no patient files or optional rendering engine."""
import argparse
import ctypes
import json
import os
from pathlib import Path
from threading import Event
import time

import numpy as np
from piriview.segmentation.effects import EffectRequest, calculate_effect
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.smart_seed import SmartSeedOptions
from piriview.segmentation.seed_preview import PreviewSeed


def memory_bytes():
    """Resident/peak process working set, including native NumPy/SciPy buffers."""
    if os.name == 'nt':
        class Counters(ctypes.Structure):
            _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [
                (name, ctypes.c_size_t) for name in
                ('peak', 'working', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'page', 'peak_page')]
        counters = Counters(); counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        query = ctypes.WinDLL('psapi', use_last_error=True).GetProcessMemoryInfo
        query.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        if query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return int(counters.working), int(counters.peak)
    elif Path('/proc/self/status').exists():
        fields = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
        return int(fields['VmRSS'].split()[0])*1024, int(fields['VmHWM'].split()[0])*1024
    return None, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shape', nargs=3, type=int, default=(128, 512, 512), metavar=('Z', 'Y', 'X'))
    parser.add_argument("--seeds", type=int, choices=(1,3), default=3)
    args = parser.parse_args()
    if min(args.shape) < 49:
        parser.error('Each dimension must be at least 49')
    shape = tuple(args.shape); seed = tuple(n//2 for n in shape)
    spacing = np.array([2.5, .8, .8])
    image = np.zeros(shape, np.float32)
    # Generate only a small local target, never a whole-volume coordinate grid.
    slices = tuple(slice(c-24, c+25) for c in seed)
    coordinates = np.indices((49,49,49))-24
    truth = sum((a*s/r)**2 for a,s,r in zip(coordinates,spacing,(8.,12.,8.))) <= 1
    image[slices] = np.random.default_rng(123).normal(0,3,truth.shape) + truth*50
    item = LabelMap('benchmark', '', 'Synthetic', np.zeros(shape, np.int64),
                    np.diag([*spacing[::-1],1.]), 'synthetic', (SegmentLabel(1,'Target',(255,0,0)),), '')
    request = EffectRequest(item, 1, image, np.eye(4), (), (20.,80.), False, Event(),
        256*1024**2, kind='seeded3d', seed=seed, connectivity=6,
        smart_seed=SmartSeedOptions(True,True,sampling_diameter_mm=4., seeds=tuple(
            PreviewSeed((seed[0],seed[1]+offset,seed[2])) for offset in ((0,) if args.seeds==1 else (-3,0,3)))))
    baseline, _ = memory_bytes()
    start = time.perf_counter(); result = calculate_effect(request); elapsed = time.perf_counter()-start
    resident, peak = memory_bytes()
    prediction = result.values[slices] != 0
    overlap = int(np.count_nonzero(prediction & truth))
    count = len(result.indices); target = int(truth.sum())
    print(json.dumps(dict(shape=shape, seeds=args.seeds, seconds=round(elapsed,4), changed_voxels=count,
        dice=2*overlap/(count+target), leakage_fraction=(count-overlap)/target,
        baseline_rss_bytes=baseline, result_rss_bytes=resident, peak_rss_bytes=peak,
        peak_minus_baseline_bytes=peak-baseline if peak is not None else None,
        full_preview_bytes=item.values.nbytes, warnings=result.warnings), indent=2))


if __name__ == '__main__':
    main()
