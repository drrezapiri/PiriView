# 140.1   Read a learning curve without overclaiming

**Training loss** summarizes the objective minimized on training patches. **Validation loss** samples withheld data under the validation procedure. Loss units and even the sign depend on the objective. Read the trend under a consistent trainer. Neither value is a percentage.

The stock trainer can log epoch numbers, training and validation losses, pseudo Dice by foreground class and time per epoch. Epoch labels can begin at zero. Time for one epoch excludes some planning, loading and final evaluation work. Inspect a framework progress plot if the attempt produced one. PiriView’s Run view exposes messages and logs, without requiring a plot file.

**Why smooth a curve?** For a teaching sequence, let the old average be 0.60 and the new observation 0.80. A moving average retaining 90% of the old value becomes 0.9 × 0.60 + 0.1 × 0.80 = 0.62. This is arithmetic, not an observed fit. Stock best-checkpoint tracking uses smoothed foreground performance. Check the trainer version for its exact rule.

Patch-based pseudo Dice uses accumulated foreground counts from sampled validation batches. Sampling, class prevalence and cropping affect it. A native whole-volume measurement on all independent subjects answers a different question.

[Move an experiment without losing meaning](aicontinue.md) · [Distinguish a plateau from a failed fit](aiinterpret.md)
