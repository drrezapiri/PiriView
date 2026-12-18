# 99.1   Hand a reviewed cohort to AI Experiment

**Batch exercise 27 · Prepare training inputs without training.** Use a disposable Signal study with Cases 001 and 002. Keep the simulated predictions out of the training selection.

1. Expand each case and check Signal and the complete Reference segmentation only. Verify the channel, voxel grid, label values and patient/group ID. Check that the prediction is excluded.

2. Choose **Create Dataset…**, set **Reference annotation**, review membership and publish the Draft. Choose **Inspect version…**. Expect two cases, each with one original and one reference. The illustration shows why a whole-case selection needs scrutiny.

3. In **AI → AI Experiment…** use **Open dataset…** and **Verify dataset** to inspect a published portable input. A versioned root resolves to its latest available published revision. Record the exact revision and digest.

![Figure 334. Inspector for the earlier whole-case version. Both saved masks travel together here. Prepare a different selection for training.](../assets/manual/c-334.png)

**Check.** A verified package can still be unsuitable for a particular model. If both masks are included, revise the Draft and verify again. Confirm expected channel order, label convention, observation independence and training eligibility in AI Experiment.

[Prediction workflow](study9902.md) · [Evaluate external masks](study9904.md)
