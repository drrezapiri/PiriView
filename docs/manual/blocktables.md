# 119.3   Locate measurements and provenance in the ZIP

Extract the combined CSV ZIP. Begin with **cases.csv**. Check status and reason for every case. Retain the full checkpoint hash, run ID and result digest.

| File | How to use it |
|---|---|
| summary.csv | Read selected headline measures. Use Results for the complete chosen list. |
| results_long.csv | Filter by case, source, region, scope, Metric ID and method version. Keep unit, status and reason. |
| per_slice.csv | Check native axis and one-based plane number for recorded slice results. Avoid duplicating these in totals. |
| histograms.csv | Check bin edges, counts, fractions, support and units. |
| sources.csv | Verify each source and its recorded evidence. |
| provenance.csv | Read recorded analysis information. Reassemble multipart payloads in ascending part order within the same record. |
| dictionary.csv | Look up measurement definitions and interpretation. |
| export_settings.csv | Recover the format, layout and selection used for this export. |

**analyses.json** carries structured analysis data. **manifest.json** lists files and checksums. Retain both. Tables depend on the saved results and chosen profile. CSV text may carry a leading apostrophe for spreadsheet protection. Import numeric columns as numbers and identifiers as text.

[Export separate files with fewer columns](blockprofile.md) · [Verify a slice export and resolve size errors](blockexportcheck.md)
