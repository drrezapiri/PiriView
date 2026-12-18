# 126.1   Trace the local data flow

![Figure 419. Explanatory diagram. Follow one training study down the page. A new image enters at the last step.](../assets/manual/a-local.png)

The desktop manages the study, launches work, reads status and checks the relationship between results and the initiating request. Local workers execute framework code using the selected interpreter. The engine converts data and runs nnU-Net. PyTorch performs the numerical work on CPU or a supported CUDA device.

**Connectivity.** Managed installation downloads packages. Obtaining a model, signing in for collaboration or using a network drive can also involve a network. The local execution paths do not require sending image data to a hosted prediction service. External code and operating-system services have their own behavior. Local execution alone cannot establish network isolation.

Use the local identity for installation, local experiments, models, predictions and local Batch work. Team assignments and invitations have separate [account and permission rules](blockteam.md).

[Choose the right AI window](aichoice.md) · [Find the records that belong together](aifiles.md)
