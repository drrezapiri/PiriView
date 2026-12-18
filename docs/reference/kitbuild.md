# Reproduce a synthetic example

No programming is required. The images, masks, design examples and recorded exports are ready to open. For reproducible teaching, begin from a fresh extraction. Record file, case, grid, label, scope and units before comparing a value with the reference.

| Resource | What it describes |
|---|---|
| README.txt and dataset.py | Original Thorax materials, artificial DICOM and scalar fields. Use Reference.json for positions and intensities. |
| START_HERE.txt and segmentation_case.py | The earlier extension adding Lab. Read this file for the Lab exercise only. |
| STAGE.txt and volume_case.py | 3D teaching geometry and calculated values. |
| Vascular and Pulmonary START.txt | Workspace-specific inputs. See vessel_case.py and lung_case.py for synthetic geometry and reference calculations. |
| batch_case.py and block_case.py | The twelve-case and three-case studies. Keep Batch/Examples with the corresponding calculation examples. |
| ai_case.py | Deterministic shapes, assignment table and workflow examples. The script extends the preceding Batch archive and uses AI/Design. |

To regenerate selected material, read the matching script’s input and destination instructions first. Keep supporting generators together. Use a separate working directory with Python and the listed dependencies. Earlier generators produce subsets and can depend on previous files. Keep supplied example exports when exact run identifiers matter.

Each earlier checksum list applies to its own subset. The archive index is a reading aid. It is not a new source image, input manifest or expected application result.

[First case](case.md) · [Worked examples](lessons.md)
