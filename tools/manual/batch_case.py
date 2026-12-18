"""Rebuild the cumulative tutorial and the independent three-case Batch key."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np
from scipy.spatial.distance import cdist

GRID = np.diag([1., 1., 2., 1.])
GRID[:3, 3] = (-24, -20, -12)
BOXES = {'A': (10, 8, 4, 2, 10), 'B': (5, 4, 2, 0, 5), 'C': (4, 4, 2, 0, 2)}


def faces(mask):
    """List exposed faces by direct enumeration in file coordinates."""
    points, areas = [], []
    for centre in np.argwhere(mask):
        for axis in range(3):
            for sign in (-1, 1):
                offset = sign * np.eye(3, dtype=int)[axis]
                if not mask[tuple(centre + offset)]:
                    points.append((centre + offset / 2) * [1, 1, 2])
                    areas.append((2, 2, 1)[axis])
    return np.array(points), np.array(areas)


def scores(ref, test, signal):
    p, a = faces(ref)
    q, b = faces(test)
    matrix = cdist(p, q)
    d = np.r_[matrix.min(axis=1), matrix.min(axis=0)]
    weights = np.r_[a, b]
    tp, fp, fn = (int(m.sum()) for m in (ref & test, test & ~ref, ref & ~test))
    values = signal[ref].astype(float)
    return dict(tp=tp, fp=fp, fn=fn, dice=2*tp/(2*tp+fp+fn), iou=tp/(tp+fp+fn),
                precision=tp/(tp+fp), recall=tp/(tp+fn), hd100_mm=float(d.max()),
                hd95_mm=float(np.quantile(d, .95, method='linear')), points=len(d),
                area_mm2=float(weights.sum()), surface_dice={str(t): float(weights[d <= t].sum()/weights.sum())
                                                            for t in (0, 1, 2)},
                reference=dict(count=len(values), ml=len(values)*.002, mean=float(values.mean()),
                               population_sd=float(values.std()), minimum=float(values.min()),
                               maximum=float(values.max()), median=float(np.median(values)),
                               axial_counts=[int(x) for x in ref.sum(axis=(0, 1))]))


def cohort():
    files, results = {}, {}

    def add(stem, data, labels=None, grid=GRID):
        image = nib.Nifti1Image(data, grid)
        image.header.set_xyzt_units('mm')
        image.set_sform(grid, 1)
        image.set_qform(grid, 1)
        files[f'Blocks/{stem}.nii.gz'] = gzip.compress(image.to_bytes(), compresslevel=9, mtime=0)
        if labels:
            files[f'Blocks/{stem}_labels.json'] = json.dumps(dict(labels=labels)).encode()

    x, y, z = np.indices((48, 40, 12))
    for index, (case, (w, h, depth, shift, width)) in enumerate(BOXES.items()):
        signal = (100*index + x + 2*y + 10*z).astype(np.float32)
        ref = np.zeros(x.shape, dtype=np.uint8)
        test = np.zeros_like(ref)
        ref[18:18+w, 16:16+h, 4:4+depth] = 1
        test[18+shift:18+shift+width, 16:16+h, 4:4+depth] = 7
        ref[9:12, 12:15, 5:7] = 2
        test[9:12, 12:15, 5:7] = 8
        add(f'{case}/Signal{case}', signal)
        add(f'{case}/Ref{case}', ref, {1: 'Block', 2: 'Marker'})
        add(f'{case}/Test{case}', test, {7: 'Block' if case != 'C' else 'Focus', 8: 'Marker'})
        results[case] = scores(ref == 1, test == 7, signal)
        if case == 'A':
            offset = GRID.copy()
            offset[0, 3] += 65
            add('Challenges/Displaced', ref, {1: 'Block', 2: 'Marker'}, offset)
            add('Challenges/Ambiguous', ref)
            add('Channels/First', signal + 400)
            add('Channels/Second', signal * 2 + 800)
            add('Channels/Target', ref, {1: 'Block', 2: 'Marker'})
    add('Challenges/Unlabelled', (x + 3*y + z).astype(np.float32))
    tp, fp, fn = [sum(row[key] for row in results.values()) for key in ('tp', 'fp', 'fn')]
    dice = [row['dice'] for row in results.values()]
    results['cohort'] = dict(macro_dice=float(np.mean(dice)), sample_sd=float(np.std(dice, ddof=1)),
                             micro_dice=2*tp/(2*tp+fp+fn), micro_iou=tp/(tp+fp+fn))
    files['Blocks/Checks.json'] = json.dumps(results, indent=2).encode()
    files['Blocks/START.txt'] = b"""PiriView | Batch Workspace practice | chapters 102 to 124
All data are invented. Keep this extracted tree intact and use a new project
outside it. Start with A alone. Add the three NIfTI files as one proposal.
Choose SignalA as Image, RefA and TestA as Segmentations on SignalA. Leave
the sidecars beside the files. Preview and confirm. Repeat for B and C.
Use one channel named image and no template labels. Keep CT off.
Compare Ref to Test. Map 1 to 7 (Block to Focus in C) as group Block.
Map 2 to 8 separately as Marker. The check key covers Block only.
Signal = case offset (0,100,200) + x + 2y + 10z in zero-based file axes.
Values have no clinical units. Volume uses 1 x 1 x 2 mm voxels.
Challenges is separate. Displaced has a deliberately wrong origin.
Ambiguous lacks label names. Unlabelled is an image without a segmentation.
Channels is for a second project with two roles, first and second.
Only here, First is a simulated CT phantom (synthetic HU). Confirm CT on
First only. Review and add a fusion with Second as the scalar overlay
before registering the workspace. Target belongs to First.
Do not recursively add the entire tutorial tree. Never transfer real data.
Rebuild with block_case.py. SHA256SUMS_DOC08 covers all other members.
Older manifests cover their original subsets.
"""
    return files


def cumulative(examples):
    if Path(__file__).name == 'block_case.py':
        import batch_case as cohort_case
    else:
        import cohort_case
    files = cohort_case.cumulative(examples)
    files.update(cohort())
    files['block_case.py'] = Path(__file__).read_bytes()
    files['SHA256SUMS_DOC08'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())).encode()
    return files


if __name__ == '__main__':
    examples = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent/'Batch/Examples'
    with zipfile.ZipFile(Path(sys.argv[1]), 'x') as archive:
        for name, data in sorted(cumulative(examples).items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
