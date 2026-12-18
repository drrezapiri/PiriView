# 110.4   Reconcile positions, coverage and values

Use a single region on a single source. Start with [the counting rules](counts.md). In the unmodified study, A gives 320 region positions, 320 covered, 320 finite, zero excluded and zero uncovered. These counts answer different questions.

| Check | Interpretation when it fails |
|---|---|
| Covered + uncovered = region positions | Check that the rows describe the same region and scope. |
| Finite + excluded = covered | Look for invalid values within the sampled support. |
| Finite = region positions | Inspect both geometry and value validity before comparing means. |

A region can retain its geometric volume while the usable intensity count falls. An image outside its extent has no measured zero there. Preserve the unavailable reason for an unsupported calculation.

## Investigate a difference

1. Reopen the exact case. Check the segmentation reference, source channel, confirmed relationship and overlay edges.
2. Verify that label coverage describes the intended extent. A deliberately partial annotation changes what the number represents.
3. Check native indices, units and optional filters. Revisit [Geometry and quality control](blockqc.md) before repairing anything. Save a corrected revision and run a new calculation.

> A successful job can contain unavailable metrics. Review the denominator for each result before combining cases.

[Read one stack and its individual slices](blockstack.md) · [Build a repeatable metric list](blockbasic.md)
