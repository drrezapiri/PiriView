# 125.2   Follow one case through a study

Imagine a synthetic block on a noisy image. Your reference includes its edge. Another reader excludes that edge. Even a perfectly repeated prediction would answer a different question under these two definitions. Agree on a labelling rule before training.

| Term | What changes at this step |
|---|---|
| Training | A forward pass produces scores. A loss quantifies disagreement with the target. An optimizer updates weights using gradients. One update can use several sampled patches. |
| Epoch | The trainer completes a defined amount of work. Patch sampling means one epoch need not visit every voxel once. |
| Validation | Separate cases help compare settings or checkpoints. Repeated decisions based on them make them part of development. |
| Checkpoint | The trainer writes weights and associated state. An inference copy may omit information needed to continue training. |
| Inference | With weights fixed, the model computes a proposal for a compatible new input. The output mask is a candidate annotation. |
| Independent test | Apply the fixed procedure to untouched subjects. Include failures in the accounting. |

**Try the distinction.** In Batch/Cases/Case_001, open Signal with Reference and Prediction. These masks were constructed mathematically. They illustrate [evaluation](study9904.md) without a trained network. The original prediction, a corrected copy and an independent reference have different purposes.

[From an image to a proposed mask](aistart.md) · [Choose the right AI window](aichoice.md)
