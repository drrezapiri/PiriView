# 147.3   Recognize a rejected or limited result

The adapter reads the original spacing and array, checks shapes and finite values and runs the plan’s preprocessing once. Resampling and axis changes are recorded for inverse mapping. It combines the network scores, converts them to categorical labels and returns the expected input-grid extent. A selected plane retains its own physical location.

**If input is refused**, check the original source, unit declaration, number of channels, orientation and spatial dimension. A neural network trained on two channels cannot be made compatible by loading the same image twice. A 3D scan reduced to a screenshot does not become a correctly positioned 2D medical input.

**If output is empty**, read the task policy. A valid_empty declaration permits an empty prediction. A failure policy rejects it. For a required localization target, absence can stop a whole pipeline. Check the class mapping, intended population and actual coverage. A blank overlay can also be a hidden label or an off-plane result.

**If output is displaced**, discard it. Review native orientation and affine, the choice of visit, planned coverage and any selected-slice metadata. Do not drag a mask to resemble a reference and score the shifted copy as the original model prediction.

[Know what the worker returns](aiscores.md) · [Inspect every proposed output](aipending.md)
