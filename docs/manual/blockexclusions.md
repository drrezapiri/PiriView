# 117.3   Account for every case behind a summary

Scroll right in **Cohort summary**. Read each metric and group separately. The eligible count can change between rows of a single run.

![Figure 394. Check unavailable values, both-empty exclusions, failure counts and the recorded reasons.](../assets/manual/b-exclusions.png)

1. For a macro row reconcile mapped cases with eligible, unavailable and excluded both-empty cases. Failed jobs can already contribute to unavailable counts. Do not add failures twice.
2. Check reference positives, both-empty pairs and comparison-only positives. A group omitted from a case’s mapping contributes no entry for that case. Compare with the intended cohort list.
3. For Surface Dice also check tolerance. At 1 mm the Block mean is (0.678571 + 1 + 0.75) / 3 ≈ 0.809524. Override A to 2 mm and only B and C remain at 1 mm, giving 0.875. The 2 mm stratum has one value and no sample SD.
4. For micro, check the number of cases with usable count triples. A missing surface measure alone need not remove a case from voxel overlap.

> Retain the mapping and reasons with the summary. A higher mean after an exclusion can reflect a different set of cases.

[Pool voxel counts before dividing](blockmicro.md) · [Read a job before acting on it](blockjobs.md)
