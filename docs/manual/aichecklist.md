# 155.5   Keep the methods reconstructible

Keep these entries in the study record. Use actual values from the saved evidence, recording unknowns explicitly.

| Record | Information another researcher will need |
|---|---|
| Application and environment | PiriView version, OS, provider ID, Python environment, framework and dependency versions, actual CPU or GPU and device index. |
| Cohort | Inclusion and exclusion rules, acquisition context, Dataset ID, revision, digest, snapshot, checkpoint and stable case identifiers. Describe grouping without publishing identifying keys. |
| Supervision and split | Reference authorship, label definitions, missing coverage, channel order, patient-level assignments, held-out list, number of independent groups, split method and seed. |
| Preparation | Native geometry, slice policy and fields, conversion, preprocessing revision, spacing, normalization, resampling, plans and configuration. |
| Training | Trainer, epoch schedule, patch and batch size, seed controls, augmentation recipe, folds attempted and completed, interruptions and checkpoint choice. |
| Deployment | Package digest and version, folds, combination, device, mirroring, cleanup, exact workflow JSON, revision, selected planes and manual interventions. |
| Analysis | Reference and comparison versions, metric definitions, units, surface tolerance, weighting, failures, exclusions, independent versus internal evaluation, run ID and export identity. |

A seed cannot eliminate every runtime difference. Describe departures from the original protocol and distinguish requested settings from evidence of completed work.

[Freeze, apply and report](aistudyapply.md) · [Report denominators at each decision](aimethods.md)
