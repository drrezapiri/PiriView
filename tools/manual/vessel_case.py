"""Vascular laboratory. Run python vessel_case.py new.zip in the extracted root."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np
from scipy.integrate import quad
from scipy.spatial import cKDTree

from volume_case import complete

CASES = ('Straight', 'Oblique', 'Curve', 'Tortuous', 'Focal', 'Aorta', 'Long')


def vessels(only=CASES):
    files = {}
    report = {}
    for case in only:
        big = case == 'Long'
        half = np.array([80, 72, 200] if big else [64, 64, 104])
        step = np.array([.8, .8, 1.5] if big else [.5]*3)
        shape = half*2+1
        affine = np.diag([*-step[:2], step[2], 1.])
        affine[:3, 3] = -affine[:3, :3] @ half
        x, y, z = np.ix_(*[(np.arange(n)-h)*s for n,h,s in zip(shape,half,step)])
        routes = {}
        root = 'Vascular/'+case+'/'
        info = report[case] = dict(shape_xyz=shape.tolist(), spacing_mm=step.tolist(),
                                  ras_affine=affine.tolist(), lengths_mm=routes)
        csv = ['route,i,j,k,L_mm,P_mm,S_mm,distance_mm,radius_mm,diameter_mm,area_mm2']

        def route(name, points, distances, radii):
            routes[name] = round(float(distances[-1]), 8)
            for p, d, r in zip(points, distances, radii, strict=True):
                csv.append(name+','+','.join(f'{a:.7f}' for a in
                           (*((p/step)+half), *p, d, r, 2*r, np.pi*r*r)))

        a = 285 if big else 48
        t = np.linspace(-a, a, 381 if big else 193)
        zero = np.zeros_like(t)
        radii = zero+5
        u = np.sqrt(x*x+y*y)
        if case in ('Curve', 'Tortuous'):
            amp, omega, radius = (17, np.pi/96, 4) if case == 'Curve' else (11, np.pi/24, 3)
            def offset(h):
                return amp*np.sin(omega*(h+a))
            knots = np.linspace(-a, a, 9601)
            tree = cKDTree(np.column_stack((offset(knots), knots)))
            d = tree.query(np.stack(np.broadcast_arrays(x, z), axis=-1))[0]
            field = np.sqrt(d*d+y*y)-radius
            distance = [quad(lambda h: np.hypot(1, amp*omega*np.cos(omega*(h+a))), -a, v)[0] for v in t]
            route('axis', np.column_stack((offset(t), zero, t)), distance, zero+radius)
        elif case == 'Oblique':
            q = np.clip(.6*x+.8*z, -40, 40)
            field = np.sqrt((x-.6*q)**2+y*y+(z-.8*q)**2)-5
            v = np.linspace(-40, 40, 161)
            route('axis', np.column_stack((.6*v, 0*v, .8*v)), v+40, 0*v+5)
        else:
            def radius(h):
                if case in ('Focal', 'Aorta'):
                    return 3+2*np.clip((np.abs(h)-5)/8, 0, 1)
                if big:
                    return 6-3*np.clip((h+90)/180, 0, 1)
                return h*0+5
            field = np.sqrt(u*u+np.maximum(0, abs(z)-a)**2)-radius(z)
            route('axis', np.column_stack((zero, zero, t)), t+a, radius(t))
            if case in ('Focal', 'Aorta', 'Long'):
                ratio = radius(t).min()/radius(t).max()
                info.update(diameter_loss_pct=round(100*(1-ratio), 6),
                            area_loss_pct=round(100*(1-ratio**2), 6))
            if case == 'Aorta':
                for name, start, delta, r in [
                        ('left', 18, (27, 0, 5), 2.5), ('right', 18, (-25, 0, -4), 2),
                        ('anterior', 32, (0, -25, -6), 2.5),
                        ('forkL', -32, (15, 0, -16), 3), ('forkR', -32, (-15, 0, -16), 3)]:
                    dx, dy, dz = delta
                    length = np.linalg.norm(delta)
                    f = np.clip((x*dx+y*dy+(z-start)*dz)/length**2, 0, 1)
                    branch = np.sqrt((x-f*dx)**2+(y-f*dy)**2+(z-start-f*dz)**2)-r
                    field = np.minimum(field, branch)
                    v = np.linspace(0, 1, 61)
                    route(name, np.column_stack((dx*v, dy*v, start+dz*v)), length*v, 0*v+r)
        mask = (field <= 1e-10).astype(np.uint8)
        signal = np.rint(20+300*np.clip(.5-field/step[0], 0, 1)).astype(np.int16)
        if case == 'Aorta':
            signal[(field > .35) & (field < 1.7) & (y < -2) & (abs(z+16) < 4)] = 820
        info['voxels'] = int(mask.sum())
        info['central_axial_area_mm2'] = float(mask[:, :, half[2]].sum()*np.prod(step[:2]))
        files[root+'Routes.csv'] = ('\n'.join(csv)+'\n').encode()
        arrays = {case:signal, case+'Mask':mask}
        if case == 'Focal':
            arrays['Gap'] = mask.copy()
            arrays['Gap'][:, :, 101:108] = 0
        for stem, data in arrays.items():
            img = nib.Nifti1Image(data, affine)
            img.header.set_xyzt_units('mm')
            img.set_qform(affine, 1)
            img.set_sform(affine, 1)
            files[root+stem+'.nii.gz'] = gzip.compress(img.to_bytes(), compresslevel=9, mtime=0)
            if stem != case:
                files[root+stem+'_labels.json'] = b'{"labels":{"1":"Lumen"}}\n'
    files['Vascular/Checks.json'] = json.dumps(report, indent=2).encode()
    return files


def cumulative():
    files = complete()
    files.update(vessels())
    files['vessel_case.py'] = Path(__file__).read_bytes()
    files['Vascular/START.txt'] = __doc__.encode()+b"""
All data synthetic. Work on one folder at a time. Import Name.nii.gz as Image
and NameMask.nii.gz as its Segmentation. Gap replaces FocalMask for a failed
tracking exercise. Keep JSON sidecars. Do not assign clinical units.
Routes.csv uses zero-based file indices and patient LPS mm, distances from
each route start, ideal isolated cross sections excluding junctions and caps.
Checks.json uses NIfTI RAS affines. Aorta contains additional wall signal.
Curve and Tortuous use nearest centres at 0.01 mm axial steps for rasterization.
Intensity ramps model edges, not exact voxel averages. See chapters 37 onward.
SHA256SUMS_VASC covers all other members. Older checksums cover earlier subsets.
"""
    files['SHA256SUMS_VASC'] = ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(files.items())
    ).encode()
    return files


if __name__ == '__main__':
    with zipfile.ZipFile(Path(sys.argv[1]), 'x') as archive:
        for name, data in sorted(cumulative().items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
