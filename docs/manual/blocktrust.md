# 124.2   Inspect the setup and resume eligible cases

Choose **Review setup**. Read the model or workflow details, SHA-256 review identifier, runtime and scientific warnings. Changing model, channel or device requires fresh review.

![Figure 415. The checks describe separate decisions about trust, input meaning and experimental use.](../assets/manual/b-trust.png)

1. Confirm trust only for the exact reviewed files and runtime. Execution is not a security sandbox. Verify CT/HU across every case. Acknowledge applicable workflow warnings.
2. Choose **Run selected cases**. Read Case, Input checkpoint, Status, Outputs and Reason. Processing proceeds case by case. Completed candidates await review.
3. After interruption choose the saved run in history. Select specific rows for **Resume / retry selected rows** or leave the selection empty for all unfinished cases. Review the confirmation.

![Figure 416. Resume uses the saved setup even if the upper controls have changed.](../assets/manual/b-inferjob.png)

A changed software version, engine or model review requires a new reviewed run. Completed outputs can be recovered for inspection. Accepted outputs are retained. For changed inputs review the current checkpoint before starting again.

[Review an eligible model and CT channel](blockinfer.md) · [Inspect every output before acceptance](blockprediction.md)
