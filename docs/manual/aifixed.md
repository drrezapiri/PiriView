# 136.6   Recognize framework-owned parameters

**End of Tutorial 13.** Check the saved summary against your intended plan. If the planned batch is still unavailable, let preprocessing complete before deciding to override it.

| Question | Where to look |
|---|---|
| Can I type a patch size? | Read the generated plan. Larger patches increase context and activation memory. Doubling all three edges multiplies voxel count by eight. A batch reduction does not change spacing. |
| Can I edit learning rate or optimizer? | The trainer controls step size, its schedule and optimizer state. An epoch override is not a learning-rate editor. Large steps can be unstable and small steps may converge slowly. |
| Can I choose a loss or sample more foreground? | The trainer defines the objective and patch sampling. Loss penalizes prediction errors. Sampling changes which examples contribute most often. Neither is the independent endpoint. |
| Can I set half precision or workers? | Numerical precision, data loaders and process counts follow the installed backend and launcher. They are distinct from the visible device selector. |
| Can I save a checkpoint each epoch? | Checkpoint cadence and saved state belong to the trainer. Keep the run intact. There is no frequency slider. |

For a publication, retain framework and trainer versions alongside the resolved plan. Changes outside PiriView can prevent a managed worker from loading the resulting checkpoint.

[Save the identity of the fit](aiplans.md) · [Choose a training-time policy](aiaug.md)
