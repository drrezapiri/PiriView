"""Create teaching arrays and a fixed independent test list. No engine needed."""
import gzip
import json
from pathlib import Path
import sys
import zipfile

import nibabel as nib
import numpy as np


def subject(number):
    """Integer phantoms on a common file-order x,y,z grid."""
    x, y, z = np.indices((40, 40, 24))
    a = (number - 1) % 10
    b = (number - 1) // 10
    core = (x - 13 - a)**2 + (y - 15 - b)**2 + 4*(z - 11)**2 <= 49
    branch = (x - 33)**2 + (y - 11 - b)**2 <= 9
    branch &= (z >= 4) & (z <= 12 + a)
    mask = core.astype('uint8') + 2*branch.astype('uint8')
    base = (x + 2*y + z + number) % 31
    ct = (-160 + base + core*210 + branch*300).astype('int16')
    return ct, mask


def nifti(values):
    affine = np.diag([1., 1., 2., 1.])
    img = nib.Nifti1Image(values, affine)
    img.header.set_xyzt_units("mm")
    img.set_sform(affine, 1)
    img.set_qform(affine, 1)
    return gzip.compress(img.to_bytes(), compresslevel=9, mtime=0)


def practice():
    files = {}
    split = ["subject,cohort,validation_fold"]
    for n in range(1, 61):
        name = f"shape_{n:03}"
        cohort = 'Development' if n <= 50 else 'HeldOut'
        split.append(f"{name},{cohort}," + (str((n-1) % 5) if n <= 50 else ''))
        ct, mask = subject(n)
        stem = f"AI/{cohort}/{name}/{name}"
        files[stem + "_CT.nii.gz"] = nifti(ct)
        files[stem + "_Reference.nii.gz"] = nifti(mask)
        files[stem + "_Reference_labels.json"] = b'{"labels":{"1":"Core","2":"Branch"}}'
    files['AI/subjects.csv'] = ('\n'.join(split)+'\n').encode()
    files['AI/START.txt'] = b"""PiriView | AI practice | artificial shapes and simulated CT values
No models, training results or patient images. Begin with Chapter 125.
For the interface exercise use Development/shape_001 through shape_012.
Choose the CT image and Reference together. Use one role named image.
Keep each label sidecar beside its reference. Assign subject IDs yourself.
Core = 1, Branch = 2, background = 0. File grid 40 x 40 x 24, 1 x 1 x 2 mm.
For the split lesson use 50 Development subjects. Validation fold numbers
in subjects.csv describe an educational design, not an import file.
Keep 51 through 60 in HeldOut outside all planning and model choices.
For two-channel teaching see Batch/Cases. For simulated predictions
use Batch/Cases or Blocks. Repeated masks there illustrate comparison
and may be refused if split across training and validation.
Design holds unresolved examples for reading, not executable packages.
Use l3.workflow.json beside l3.package-draft.json. Compare revision 2
in l4.workflow.json. The two example.json wrappers are teaching notes.
Never supply an invented digest. There are no matching weights here.
Rebuild with Python, NumPy and nibabel using ai_case.py and the DOC08 ZIP.
SHA256SUMS_DOC08 applies to the older subset only.
"""
    source = Path(__file__).resolve()
    design = source.parent / 'AI/Design'
    if not design.is_dir():
        design = source.parents[2] / 'docs/ai/examples'
    for name in ('l3.workflow.json', 'l4.workflow.json', 'l3.package-draft.json',
                 'trachea.package-draft.json', 'multi-output.example.json',
                 'paired-training.example.json'):
        files['AI/Design/' + name] = (design / name).read_bytes()
    pair = json.loads(files['AI/Design/l3.workflow.json'])
    airway = json.loads(files['AI/Design/trachea.package-draft.json'])
    node = dict(node_id='airway', operation='model.infer', operation_version=1,
                component=dict(package_id=airway['package_id'], model_version=airway['model_version'],
                               component_id=airway['components'][0]['component_id'], package_sha256=None),
                parameters={})
    pair.update(workflow_id='shared_ct', display_name='Shared CT · independent branches',
                nodes=[pair['nodes'][0], node], parameters={},
                outputs=[pair['outputs'][0], dict(pair['outputs'][0], name='trachea',
                                                 **{'from': 'airway.labels'})],
                edges=[pair['edges'][0], {'from': 'input.image', 'to': 'airway.image'}],
                policies=dict(output_adoption='review_new_owners',
                              scientific_warning='Design only. Confirm that both targets and acquisitions are covered.'))
    files['AI/Design/shared.workflow.json'] = (json.dumps(pair, indent=2)+'\n').encode()
    files['ai_case.py'] = Path(__file__).read_bytes()
    return files


def build(base, destination):
    with zipfile.ZipFile(base) as old, zipfile.ZipFile(destination, 'x') as out:
        for entry in old.infolist():
            out.writestr(entry, old.read(entry))
        for name, value in sorted(practice().items()):
            out.writestr(zipfile.ZipInfo(name), value, compress_type=zipfile.ZIP_DEFLATED)


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
