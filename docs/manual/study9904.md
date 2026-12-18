# 99.4   Evaluate a simulated model across cases

**Batch exercise 28 · Produce a comparison table.** Use Batch/Cases, Signal study and the independent Checks.json. These simulated predictions say nothing about a trained model.

1. Import [three files per case](study7803.md). Verify study identities, mask origins and axes. Check all 12 cases. Choose **Segmentation comparison**.

2. Choose Reference and Prediction for each case. In **Map labels…** retain one Core pair. Use value 7 in 002, 010 and 011. In 011 choose Focus. Type Core in every **Cohort group**.

3. Keep all ten metrics, tolerance 1 mm, no pair overrides. Enable pooled overlap. Check 12/12 mapped. Run and review **Per-case comparison** and **Cohort summary**.

![Figure 338. Per-case results include very different agreements. Compare the small shifted object in 003 with 002.](../assets/manual/c-338.png)

4. Reopen Cases 003 and 009 visually. Compare with 012. Export the recorded comparison to Excel and CSV. Compare the actual rows with Batch/Examples.

**Check.** Dice is 0.333333 in 003, zero in 009 and 1 in 012. Pooled Dice is 0.665625. If a Branch pair was left in, review mapping counts and rerun. A high score can still hide an unacceptable local distance.

[Independent overlap](study9101.md) · [Surface displacement](study9203.md)
