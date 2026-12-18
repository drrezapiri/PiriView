# 156.5   Recover a failed prediction or transfer

| Symptom | Interpretation and recovery |
|---|---|
| Import finds no model | Locate the folder containing model.json or [original nnU-Net results](aiimporttree.md). Extract the archive first. Confirm numbered folds and supported trainer. |
| Registered but cannot start | Check the selected profile, filters, enablement, integrity, exact engine and device. Read input compatibility. A draft can be listed before it is executable. |
| Empty or unexpected label | Read the component’s empty policy, output coverage and legend. Inspect adjacent sections and original CT interpretation. An undeclared value is an error. Preserve the raw file and request the correct mapping. |
| Package export stops | Confirm completed selected folds and registry fields, disk space and a new destination. A metadata-only JSON is insufficient. Inspect any receipt warning before copying again. |
| Destination cannot use the model | Preserve relative artifacts, confirm package digest and install a compatible runtime on the destination. Transfer the workflow’s other dependencies too. |

If the source changed after review, discard the stale request, reselect the image and review again. Do not accept an unexpected result to clear a pending status. Refer to [the temporary preview](aipending.md) for the adoption boundary.

[Resolve a blocked or interrupted fit](aihelpfit.md) · [Recover a partial cohort or broken pipeline](aihelpworkflow.md)
