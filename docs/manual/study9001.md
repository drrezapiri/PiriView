# 90.1   Review more than one pair

**Batch exercise 16 · Map two independent targets.** Use Case_011 Reference and Prediction. These masks use different names and codes for the principal structure.

1. Choose **Map labels…**. Verify Branch value 2 against Branch value 2. Add a row with **Add label pair** if needed.

2. Under **Reference label** choose Core value 1. Under **Comparison label** choose Focus value 7. Check the smaller predicted structure visually.

3. Give this pair the group Core and Branch its own group Branch. For the demonstration override **Tolerance (mm)** for Branch with 2.000 and leave Core at **Use run tolerance**.

4. Remove any unintended pair with **Remove**, accept and calculate. Use only Core when reproducing Comparison.xlsx.

![Figure 305. Two reviewed pairs in one case. A different integer can represent the intended anatomy.](../assets/manual/c-305.png)

**Check.** Core Dice = 1,600 / 1,800 = 0.888889. Branch has 169 positions on each side and Dice 1. If only one side of a row is chosen, complete it or remove it. A wholly blank row is ignored.

[How suggestions work](study9002.md) · [Group names](study9003.md)
