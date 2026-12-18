# 141.1   Choose the exact fold set

![Figure 454. Models before any fold has completed. The planned slots describe future choices, not available predictors.](../assets/manual/a-deploy.png)

1. Open **Models** after reviewing [Results](airesults.md). Compare completed count with the planned experiment.
2. Choose **Deployment**. Use **All planned folds** for a complete ensemble. Every planned fold must be completed and compatible.
3. For a deliberately partial deployment choose the selected completed folds strategy and mark exactly those rows in **Deploy folds**. For one network use the one completed fold strategy. Give the subset its own version and justification.
4. Read **Details**. Check final checkpoint ownership and the common Dataset and plans. Missing, stale or incompatible artifacts prevent finalization. Changing deployment does not rewrite the experiment’s validation record.

For multiple folds the predictor preprocesses once, loads separate parameter sets and averages logits before restoring predictions. With two logits of −1 and 3 for one class, the average is 1. This illustrative arithmetic differs from averaging the weights or taking a majority vote over binary masks. Additional folds cost storage and forward passes. They do not supply a second modality.

[Read the Results table](airesults.md) · [Design a deterministic cleanup recipe](aipost.md)
