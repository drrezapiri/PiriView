"""Deterministic Batch laboratory. No PiriView imports or trained predictions.

Run beside the earlier generators. Keep Batch/Examples alongside this script
for a byte-equivalent rebuild of the recorded native exports.
"""
from pathlib import Path
import csv
import io
import gzip
import hashlib
import json
import sys
import zipfile

import nibabel as nib
import numpy as np
from scipy.spatial import cKDTree


def case(n):
    shape = (36, 28, 20) if n != 5 else (34, 30, 18)
    spacing = (2 if n == 5 else 1, 1, 2 if n in (1, 5, 12) else 1)
    x, y, z = np.indices(shape)
    signal = (n + x + 2*y + 10*z).astype('float32')
    ct = (2*signal - 850).astype('int16')

    def cube(start, width, height=10, depth=10):
        return ((x >= start) & (x < start+width) & (y >= 7) & (y < 7+height)
                & (z >= 4) & (z < 4+depth))

    r = cube(5, 10)
    p = r.copy()
    if n == 1:
        p = cube(7, 9)
    if n == 2:
        r, p = cube(5, 12, 12), cube(6, 12, 12)
    if n == 3:
        r, p = cube(5, 3, 3, 3), cube(7, 3, 3, 3)
    if n in (4, 5):
        p = cube(7, 10)
    if n in (6, 8):
        r[:] = False
    if n in (7, 8):
        p[:] = False
    if n == 9:
        p = cube(16, 10)
    if n == 10:
        p = cube(4, 12)
    if n == 11:
        p = cube(6, 8)
    if n == 12:
        r = (cube(5, 10) & (z < 6)) | (cube(5, 5, 4) & (z == 6))
        p = r.copy()
    # The second object is deliberately separate, even in the disjoint case.
    branch = ((x-29)**2 + (y-13)**2 <= 4) & (z >= 3) & (z < 16)
    core_code = 7 if n in (2, 10, 11) else 1
    ref = r.astype('uint8') + 2*branch.astype('uint8')
    pred = core_code*p.astype('uint8') + (0 if n == 10 else 2)*branch.astype('uint8')
    names = {core_code: 'Focus' if n == 11 else 'Core', 2: 'Branch'}
    if n == 10:
        pred[cube(20, 2, 2, 2)] = 9
        names = {7: 'Core', 9: 'Extra'}
    grid = np.diag([-float(spacing[0]), -1., float(spacing[2]), 1.])
    grid[:3, 3] = (18, 14, -8 if n != 5 else -12)
    return dict(Signal=signal, CT=ct, Reference=ref, Prediction=pred), grid, names, core_code


def faces(binary, spacing):
    # Independent grid-edge transitions along each file axis, including exterior.
    points, weights = [], []
    for axis in range(3):
        edge = np.diff(binary.astype('int8'), axis=axis, prepend=0, append=0)
        q = np.argwhere(edge).astype(float)
        q[:, axis] -= .5
        points.append(q * spacing)
        weights.extend([np.prod(spacing)/spacing[axis]] * len(q))
    return np.concatenate(points), np.array(weights)


def reference(n):
    a, grid, names, code = case(n)
    step = np.abs(grid.diagonal()[:3])
    ref, pred = a['Reference'] == 1, a['Prediction'] == code
    tp, fp, fn = (int(mask.sum()) for mask in (ref & pred, pred & ~ref, ref & ~pred))
    A, B = tp+fn, tp+fp
    x = a['Signal'][ref]
    out = dict(shape=list(ref.shape), ras_mm=grid.tolist(), reference=A, prediction=B,
               code=code, tp=tp, fp=fp, fn=fn, volume_mm3=A*float(np.prod(step)),
               mean=float(x.mean(dtype=float)) if A else None,
               dice=2*tp/(A+B) if A+B else 1., iou=tp/(tp+fp+fn) if A+B else 1.,
               precision=tp/B if B else None, recall=tp/A if A else None,
               hd100_mm=None, hd95_mm=None, surface_dice=None)
    if A and B:
        p, w = faces(ref, step)
        q, u = faces(pred, step)
        d = np.r_[cKDTree(q).query(p)[0], cKDTree(p).query(q)[0]]
        areas = np.r_[w, u]
        out.update(hd100_mm=float(max(d)), hd95_mm=float(np.percentile(d, 95)),
                   surface_dice={str(t): float(areas[d <= t].sum()/areas.sum()) for t in (0,1,2,3,5)})
    return out


def inputs():
    files, report = {}, {}

    def add(stem, data, grid, labels=None):
        image = nib.Nifti1Image(data, grid)
        image.header.set_xyzt_units('mm')
        image.set_sform(grid, 1)
        image.set_qform(grid, 1)
        files[stem+'.nii.gz'] = gzip.compress(image.to_bytes(), compresslevel=9, mtime=0)
        if labels:
            files[stem+'_labels.json'] = json.dumps(dict(labels=labels)).encode()

    for n in range(1, 13):
        data, grid, names, code = case(n)
        name = f'Case_{n:03d}'
        for key, value in data.items():
            add(f'Batch/Cases/{name}/{name}_{key}', value, grid,
                {'Reference': {1: 'Core', 2: 'Branch'}, 'Prediction': names}.get(key))
        report[name] = reference(n)
    files['Batch/Checks.json'] = json.dumps(report, indent=2).encode()
    data, grid, _, _ = case(1)
    prefix = 'Batch/Practice_errors/'
    add(prefix+'Wrong_origin', data['Reference'], grid.copy()+np.eye(4, k=3)*120,
        {1: 'Core', 2: 'Branch'})
    add(prefix+'Unknown', np.where(data['Reference'] == 1, 17, 0).astype('uint8'), grid)
    add(prefix+'Background', np.zeros_like(data['Reference']), grid)
    add(prefix+'Alternate/Case_001_Signal', data['Signal']+100, grid)
    add(prefix+'Missing_mask/Signal', data['Signal'], grid)
    add(prefix+'Missing_image/Reference', data['Reference'], grid, {1:'Core',2:'Branch'})
    files[prefix+'Unreadable.nii.gz'] = b'Intentionally incomplete synthetic example. No image data.'
    files['Batch/START.txt'] = b"""Start at chapter 75. All cases and predictions are synthetic.
Work on a local extracted copy. Keep the _labels.json sidecars.
Cases/Case_NNN contains one scalar Signal image, a simulated CT image and
two masks. For the one-channel study choose Signal, Reference and Prediction
from each case separately. Exclude CT. Use role image. For the second study
register both images as one workspace with explicit roles ct and signal.
Checks.json uses file order x,y,z and the Core pair only. Case_011 maps Core
to Focus. Missing Branch in Case_010 is deliberate. Empty Core in 006-008
has an explicit label definition. Never scan Practice_errors with the cohort.
Examples contains recorded PiriView exports with run-specific IDs and times.
Use the same library versions for a byte comparison. The root SHA256SUMS_BATCH
covers every other member. Prior checksum lists cover earlier subsets.
"""
    return files


def rows(filename,key):
    with zipfile.ZipFile(filename) as z:
        return [{k:v.removeprefix("'") for k,v in row.items()} for row in csv.DictReader(io.StringIO(z.read(key+'.csv').decode('utf-8-sig')))]


def verify(folder):
    """Compare the live tutorial replay against independent native arrays."""
    expected={f'Case_{n:03}':reference(n) for n in range(1,13)}
    def check(row,y):
        if y is None:
            assert row['Value']=='' and row['Status']=='unavailable',row
        else:
            assert row['Status']=='ok' and np.isclose(float(row['Value']),y,rtol=1e-10,atol=1e-12),(row,y)
    for t in (0,1,2,3,5):
        path=folder/'Examples/Comparison.zip' if t==1 else folder/'log'/f'tol{t}.zip'
        data=rows(path,'results')
        assert len(data)==120
        for row in data:
            exp=expected[row['Case']]
            assert int(row['Comparison value'])==exp['code']
            target=exp[row['Metric'].removesuffix('_count')]
            if isinstance(target,dict):target=target[str(t)]
            check(row,target)
    for name in ('Examples/Quantitative','Examples/Range','log/slice','log/repeat'):
        data=rows(folder/(name+'.zip'),'results_long')
        print(name,len(data))
        for row in data:
            n=int(row['Case'][-3:])
            a,aff,*_=case(n)
            r=a['Reference']==1
            if 'slice' in row['Scope']:
                s=int(row['Scope'].split()[-1])-1
                r &= np.indices(r.shape)[2]==s
            if 'stack' in row['Scope']:
                r &= np.isin(np.indices(r.shape)[2],(4,5,6))
            x=a['Signal'][r].astype(float)
            check(row,{'Mean': x.mean() if len(x) else None,'Minimum':min(x,default=None),'Maximum':max(x,default=None),'Region positions':len(x),'Volume':len(x)*abs(np.linalg.det(aff[:3,:3]))}[row['Measurement']])
    print('independent agreement')


def cumulative(examples):
    import lung_case
    files = lung_case.cumulative()
    files.update(inputs())
    files['batch_case.py'] = Path(__file__).read_bytes()
    for name in ('Quantitative.xlsx','Quantitative.zip','Comparison.xlsx','Comparison.zip',
                 'Range.xlsx','Range.zip','Interrupted.zip'):
        files['Batch/Examples/'+name] = (examples/name).read_bytes()
    files['SHA256SUMS_BATCH'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(files.items())).encode()
    return files


if __name__ == '__main__':
    source = Path(sys.argv[2]) if len(sys.argv)>2 else Path(__file__).parent/'Batch/Examples'
    members = cumulative(source)
    with zipfile.ZipFile(sys.argv[1], 'x') as out:
        for name, data in sorted(members.items()):
            out.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
