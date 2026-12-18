# 144.3   Select configurations and checkpoints

![Figure 463. External model selector with two illustrative folder choices before inspection. No checkpoint is loaded or supplied.](../assets/manual/a-external.png)

1. Choose one trainer/configuration. Read its channel and label information. For each numbered fold choose the explicit filename or **Omit fold**. **No checkpoint available** needs a complete source or exclusion.
2. Select 1–20 folds. The preference is final, best, then latest. If a final file is absent, determine whether the best or latest state is scientifically appropriate. Research use of a paused fit does not make it complete.
3. Use **Continue to Complete registry**. Inspect **Details**, fill the scientific card, then choose **Save draft and close** to defer or **Add to AI Models** to register.

The imported copy includes selected original weights, original dataset and plan JSON, a canonical manifest and import evidence. Review original metadata as well as edited fields. Available foreground summary values and their digest can be retained without proving that the chosen weights produced them.

[Recognize an external result directory](aiimporttree.md) · [Resolve a format mismatch honestly](aiexlimits.md)
