# 90.2   Evaluate suggested pairs critically

![Figure 306. In Case_002, the Prediction lists Branch before Core. The Core pair connects values 1 and 7.](../assets/manual/c-306.png)

A label’s integer selects voxels within one map. Its name is descriptive. Its anatomical meaning requires human interpretation. Table order and colour do not identify a structure.

For suggestions, names undergo Unicode NFKC normalization and case folding. Keep runs of a–z and 0–9. While another token remains, remove ai, pred, prediction, manual and reference at either end. Concatenate the remaining tokens. A unique matching key on both sides can suggest a pair. This is separate from filename matching during intake.

**Examples.** Manual Left Lung and Left Lung Prediction can coincide. Right Lung is different. Core and Focus need an explicit decision. Two names collapsing to the same key can invalidate automatic matching. Review laterality and ensure the key captures the intended structure.

![Figure 307. Case_011 can suggest Branch while leaving Core and Focus for manual mapping.](../assets/manual/c-307.png)

Always inspect the actual integer beside each selector. Map a known different code deliberately. Never substitute a different organ to make every case pass.

[Unexpected pairs](study9003.md) · [Missing labels](study9301.md)
