"""Generate the cumulative archive with synthetic pulmonary research cases.

Run python lung_case.py path/to/new.zip alongside the previous generators.
Requires numpy, scipy, nibabel and the earlier generator dependencies.
No PiriView imports. Values are arbitrary. File indices are x,y,z from zero.
"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np
from scipy import ndimage as ndi

CUTS = (10, 15, 19.5, 20, 20.5, 25, 30)
OPS = ("erode", "dilate", "open", "close", "smooth", "keep_largest", "fill_holes", "remove_small")
RUNS = {op: (op,) for op in OPS}
RUNS.update(oc=("open", "close"), co=("close", "open"),
            clean=("remove_small", "fill_holes", "close"))


def arrays():
    x, y, z = np.ogrid[-48:49, -40:41, -56:57:2]
    grid = np.diag([-1., -1., 2., 1.])
    grid[:3, 3] = 48, 40, -56
    right = ((x+21)/18)**2 + (y/26)**2 + ((z+3)/48)**2 <= 1
    left = ((x-23)/16)**2 + ((y-2)/23)**2 + ((z-3)/43)**2 <= 1
    labels = right.astype(np.uint8) + 2*left.astype(np.uint8)
    mask = labels > 0
    body = (x/45)**2 + (y/34)**2 + (z/95)**2 <= 1
    ct = np.where(mask, -740, np.where(body, 36, -1000))
    ct[(x*x+(y-24)**2 < 36) & (abs(z) < 44)] = 500
    ct += (3*x*y + 7*z + x - y) % 31 - 15
    a = (x+27)**2 + (y-3)**2 + z*z
    b = (x-25)**2 + (y+2)**2 + (z-4)**2
    signal = np.where(mask, 38 + (x+2*y-z) % 21, 0).astype(np.float32)
    signal = np.where(a <= 144, 20+.5*((x+z) % 3-1), signal).astype(np.float32)
    signal[a <= 100] = 15
    signal[a <= 9] = 53
    signal[b <= 64] = 25
    signal[b <= 36] = 10
    signal[(x+14)**2 + (y-3)**2 + z*z <= 9] = 10
    for px, py, pz, v in [(-23,-10,20,-5), (21,8,-20,0), (25,9,22,10)]:
        signal[(x-px)**2+(y-py)**2+(z-pz)**2 <= 4] = v
    later = signal.copy()
    later[(a > 64) & (a <= 144)] = 45
    shifted = np.roll(signal, 9, axis=0)
    flawed = labels.copy()
    flawed[a < 81] = 0
    flawed[(x*x+y*y+z*z) <= 64] = 1
    flawed[:,:,40:] = 0
    partial = grid.copy()
    partial[2,3] += 48
    offset = grid.copy()
    offset[0,3] -= 9
    coarse = grid.copy()
    coarse[0,0] = coarse[1,1] = -2
    return {
        "Thoracic": (ct.astype(np.int16), grid), "Signal": (signal, grid),
        "Sides": (labels, grid), "Offset": (labels, offset), "Repair": (flawed, grid),
        "Later": (later, grid), "Tenfold": (10*signal, grid),
        "Shift": (shifted, grid), "Partial": (signal[:,:,24:], partial),
        "Coarse": (signal[::2,::2,:], coarse),
    }


def classify(signal, domain, cutoff):
    return np.where(domain & np.isfinite(signal), np.where(signal <= cutoff, 1, 2), 0).astype(np.uint8)


def record(values, size=2):
    a, b = [int(np.sum(values == k)) for k in (1, 2)]
    return dict(defect=a, normal=b, total=a+b, defect_ml=a*size/1000, normal_ml=b*size/1000,
                total_ml=(a+b)*size/1000, percent=100*a/(a+b),
                components=int(ndi.label(values == 1)[1]))


def independent(values, steps):
    """3D face components, 60 mm³ limit, 2 mm Euclidean ball or sigma."""
    domain = values > 0
    f = values == 1
    x, y, z = np.ogrid[-2:3, -2:3, -2:3]
    ball = x*x + y*y + (2*z)**2 <= 4
    for op in steps:
        if op == "smooth":
            f = ndi.gaussian_filter(f.astype(float), (2,2,1), mode="constant", truncate=3) >= .5
        elif op == "fill_holes":
            f = ndi.binary_fill_holes(f)
        elif op in ("keep_largest", "remove_small"):
            labels, n = ndi.label(f)
            bins = np.bincount(labels.flatten())
            if n:
                f = (labels == 1 + np.argmax(bins[1:]) if op == "keep_largest"
                     else f & (bins[labels]*2 >= 60))
        else:
            func = dict(open=ndi.binary_opening, close=ndi.binary_closing,
                        erode=ndi.binary_erosion, dilate=ndi.binary_dilation)[op]
            f = func(np.pad(f, 4), structure=ball)[4:-4,4:-4,4:-4]
        f &= domain
    return np.where(domain, np.where(f, 1, 2), 0).astype(np.uint8)


def coarse_reference(signal, domain):
    # Interpolate validity separately. Every positively weighted corner must exist.
    factors = tuple(n/k for n,k in zip(domain.shape, signal.shape))
    valid = ndi.zoom(domain[::2,::2].astype(float), factors, order=1) == 1
    return classify(ndi.zoom(signal,factors,order=1), domain & valid, 20)


def references(data):
    s, side = data["Signal"][0], data["Sides"][0]
    domain = side > 0
    ref = classify(s, domain, 20)
    later = classify(data["Later"][0], domain, 20)
    result = {"cutoffs": {str(c): record(classify(s, domain, c)) for c in CUTS},
              "operations": {k: record(independent(ref, ops)) for k,ops in RUNS.items()},
              "sides": {name: record(classify(s, side == i, 20)) for i,name in enumerate(("Right","Left"),1)},
              "coarse": record(coarse_reference(data["Coarse"][0], domain)),
              "partial": record(ref[:,:,24:]), "later": record(later),
              "later_clean":record(independent(later, RUNS["clean"])),
              "repair": record(classify(s, data["Repair"][0] > 0, 20)),
              "counts": {str(v): int(np.sum((s == v) & domain)) for v in (-5,0,19.5,20,20.5)}}
    assert np.array_equal(ref, classify(data["Tenfold"][0],domain,200))
    return result, ref


def pulmonary():
    data = arrays()
    report, ref = references(data)
    grid = data["Thoracic"][1]
    data["Expected"] = ref, grid
    report["geometry"] = {}
    files = {}
    for key,(a,affine) in data.items():
        im = nib.Nifti1Image(a, affine)
        im.header.set_xyzt_units("mm")
        im.set_sform(affine,1)
        im.set_qform(affine,1)
        report["geometry"][key] = dict(shape=a.shape, ras_mm=affine.tolist())
        files[f'Pulmonary/{key}.nii.gz'] = gzip.compress(im.to_bytes(), compresslevel=9, mtime=0)
        if key in ("Sides","Repair","Offset","Expected"):
            names = ["Right","Left"] if key!="Expected" else ["Low reference","High reference"]
            files[f'Pulmonary/{key}_labels.json'] = json.dumps({"labels":dict(enumerate(names,1))}).encode()
    files["Pulmonary/Checks.json"] = json.dumps(report,indent=2).encode()
    files["Pulmonary/START.txt"] = b"""All synthetic. Start at chapter 55. Each run uses Thoracic as Image
(confirm CT), one other Image (normally Signal, leave CT unchecked) and
Sides as Segmentation only against Thoracic. Keep JSON sidecars. Do not load
the whole directory at once. Repair is an intentionally flawed alternative.
Offset has a deliberately incorrect origin. Inspect and reject for analysis.
Expected is the independent bilateral labelmap at 20 on Signal. For checking
only, load as a separate segmentation on Thoracic in a fresh case.
Signal, Tenfold, Later, Shift, Partial and Coarse are alternative overlays.
Shift deliberately displaces values 9 columns. Partial starts at file slice 24
(zero based). Coarse keeps even rows and columns. Later shares the same anatomy.
All values are arbitrary. No patient data, clinical cutoffs or model weights.
Checks.json uses mL for volumes. Operations are 3D on Signal at 20 with
2 mm radius or sigma, 60 cubic mm removal and unrestricted filling.
oc = opening then closing, co = reverse, clean = remove, fill, close.
Rebuild with lung_case.py. SHA256SUMS_LUNG covers every other member.
Earlier manifests describe their own subsets only.
"""
    return files


def cumulative():
    import vessel_case
    files = vessel_case.cumulative()
    files.update(pulmonary())
    files['lung_case.py'] = Path(__file__).read_bytes()
    files["SHA256SUMS_LUNG"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in sorted(files.items())).encode()
    return files


if __name__ == "__main__":
    with zipfile.ZipFile(Path(sys.argv[1]), "x") as archive:
        for name, data in sorted(cumulative().items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
