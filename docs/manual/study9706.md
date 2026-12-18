# 97.6   Check recorded values independently

**Batch exercise 26 · Reproduce two exported measurements.** Use Case_001, Batch/Checks.json and the native exports. Choose the same recorded jobs before **Export run…**. Keep the original ZIP as a reference.

1. In Quantitative.xlsx select Cases → Case_001, copy the Run ID and filter Results. Check Reference, Core, Whole volume and Mean. Compare the five rows below with results_long.csv.

2. In Comparison.xlsx locate the same case by Case ID and verify the Core mapping. Divide twice 800 by 1,900. Compare with results.csv using the stored value, not rounded screen text.

![Figure 331. External Calc detail. The outlined column gives 1,000 voxels and 2,000 mm³ for Case_001. Mean is in source values.](../assets/manual/c-331.png)

3. Independently count Reference = 1 and Prediction = 1 in the NIfTI arrays. For other cases use the code in Checks.json. Count their intersection. Compare all [five tolerance results](study9203.md).

**Check.** Mean 118.5 and Dice 0.8421052631578947. The supplied examples agreed across workbook and CSV within floating-point precision. Missing numbers stayed blank. If values differ, check extent, checkpoint, code and decimal import before rounding.

[Data extraction](study9707.md) · [Surface reference](study9205.md)
