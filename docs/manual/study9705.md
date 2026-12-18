# 97.5   Read a comparison workbook

Open Batch/Examples/Comparison.xlsx. Its eight sheets preserve the comparison separately from quantitative export presets.

| Sheet | What to keep |
|---|---|
| Cases | Case identity, checkpoint SHA256, status, reason, run ID, digest and freshness. |
| Results | Reference and comparison map names and IDs, label names and integers, pair status, tolerance, Metric, Method version, Value, Unit, Status and Reason. |
| Provenance | Both content hashes and revisions, shapes, LPS affines, lattice, sampling policy, mapping ID and evidence, surface method, tolerance, software, times, user and result digest. |
| Dictionary | The definitions and methods relevant to the comparison. |
| Cohort Summary | One row per group, metric, aggregation and applicable tolerance. Inspect counts, exclusions, reasons, estimate and dispersion. |
| Label Mapping | One row per mapped pair. Check mapping origin, suggestion method, override and effective tolerance. |
| Frozen Configuration | Snapshot digest and numbered JSON parts. Concatenate in part order before parsing. |
| Aggregation Dictionary | Policy, definition, empty policy and metric selection. |

**Check.** Expect 12 Core pair mappings, 120 Results rows and 17 summary rows. Ten are macro rows and seven are pooled. The comparison ZIP also contains analyses.json, cohort.json and manifest.json. Preserve their association with the exported tables.

[Group semantics](study9003.md) · [Independent check](study9706.md)
