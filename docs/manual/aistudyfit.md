# 155.3   Prepare the five fits

5. Publish the development snapshot. In **AI Experiment** open that exact package and create a named experiment. Record the Dataset digest. Choose image as Input and both segmentation labels as Target.
6. In **AI Engines…** identify the available Local nnU-Net runtime. Record the interpreter, package versions and usable device. If no engine is installed, complete the study design on paper.
7. Make the [five-fold assignment](aisplit.md) using the saved CSV as a guide. Use the partition editor to reproduce the actual roles. Expect 40 training and ten validation subjects in each fit. Automatic K-fold alone does not promise the CSV order.
8. Select the supported full-resolution plan if available. Save settings, keep the declared z-score normalization and prepare the Dataset with the engine. Record the plans, target spacing and patch size.
9. Set the intended schedule, batch policy, seed, augmentation and device. Keep output storage separate. Decide before fitting whether deployment requires all five compatible finals.
10. For an authorized study, use **Run → All folds**. Read the [fold log](ailogread.md), validation membership and native results. A failure needs a recorded reason and a recovery decision.

**Stopping point.** The exercise supplies no computed fit. If results are absent, do not report a model, learning curve or numerical outcome for the 50-case design. Use the existing simulations on the next page to rehearse analysis.

[Design a complete research exercise](aistudy.md) · [Freeze, apply and report](aistudyapply.md)
