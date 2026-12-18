# 136.5   Save the identity of the fit

![Figure 446. Plan information before discovery. The dataset number is an identifier. A blank plan is not a network description.](../assets/manual/a-planner.png)

**Training seed** accepts 0–2,147,483,647. Start with the study seed (42 in this exercise). A larger seed is simply another initialization value. Record augmentation and partition seeds separately. A hidden **Legacy selected fold** accommodates older zero-based selections up to 19. Use **Run** to select current folds.

**Output directory** starts in experiment storage. Use **Choose new…** for a fresh writable destination outside the portable Dataset. Do not point a second fit at the first fit’s folder.

**nnU-Net dataset number** accepts 1–999. The generated default uses 500 plus the first eight hexadecimal digits of the content hash interpreted as an integer modulo 400. A collision is possible. Record both number and full identity. **Configuration ID**, **Plan Details** and **Plans identifier** reflect the selected plan, normally nnUNetPlans.

Keep **Trainer class** at **nnUNetTrainer** for the stock path. A text box cannot install a custom trainer. Choose **Save settings**, then return to [preparation](aiprepstep.md). If a change requires fresh work, preserve the original before continuing.

[Set compute, epochs and batch size](aifit.md) · [Recognize framework-owned parameters](aifixed.md)
