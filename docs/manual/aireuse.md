# 135.4   Reuse preparation or request another revision

**Details** includes engine, backend, backend version, preprocessing location, fold plan and the saved configuration. Copy these details alongside your preparation record. A similar folder name alone does not establish a match.

| Change | Decision |
|---|---|
| A new source correction | Save the case and publish a new Dataset. Compare the foreground mapping, then prepare against that snapshot. |
| Dimensions, configuration, selected slices, channel order, label binding, normalization or plans change | Reassess the representation. Expect preparation for the new identity. |
| Different folds or seed | Confirm membership and regenerate split records. Compatible prepared pixels may be reusable. |
| Device, epochs or training batch change | Review the fit settings and output ownership. These controls do not resample the source image. |
| Missing prepared data, changed engine or uncertain provenance | Check the actual version and location. Request a clean preparation if compatibility cannot be established. |

**Reprocess** advances the preparation revision. Use it deliberately. Preserve prior run directories and any model you need before rebuilding. If **Cancel** interrupted conversion, wait for the worker to stop and inspect the displayed failure. Correct the source of the interruption and run preparation again. Incomplete files do not establish readiness.

[Follow the values through conversion](aiconversion.md) · [Select a trainable configuration](aiconfig.md)
