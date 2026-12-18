# 97.4   Read a quantitative workbook

Open Batch/Examples/Quantitative.xlsx. **Range.xlsx** adds Per-slice. Both were produced through the application with all available tables and synthetic names.

| Sheet | Unit of observation and key columns |
|---|---|
| Cases | One row per requested case including failures. Case, Patient / group, Case ID, Checkpoint ID and SHA256, Status, Reason, Run ID and Result digest. |
| Summary | Selected headline measures, falling back to selected rows if no headlines apply. Avoid adding these to Results. |
| Results | One measurement per source, region and scope. Inspect source and region keys, Scope ID, Metric ID, Method version, Measurement, Value, Unit, Status and Reason. |
| Per-slice | Native slice rows with Native axis and Slice (1-based). A subset of Results. |
| Histograms | One row per bin, limits, inclusion flag, counts, fractions, accumulated values, density and coverage information. |
| Sources | Original series, modality, quantity, unit, dimensions, affine, mapping evidence and source identity. |
| Provenance | Record kind and key with JSON payload. Reassemble parts numerically within each record. |
| Data Dictionary | Field and metric identifiers, definitions, versions, types, unit and missing-value rules. |
| Export settings | Profile, Version, Settings JSON and Policy. |

[See the numerical check](study9706.md) · [CSV equivalents](study9707.md)
