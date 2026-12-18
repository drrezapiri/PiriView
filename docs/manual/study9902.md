# 99.2   Locate inference and acceptance controls

No trained models are included. The following controls require independent compatible software and trusted artifacts. No model was run for these examples.

End review, check whole cases and choose **AI inference…**. Choose **Model / workflow**, **CT input → case channel** and **Execution device**. This route expects one verified CT/HU role and an eligible saved 3D model or workflow. CPU and CUDA choices do not establish hardware availability. Check resource limits in the dialog.

![Figure 335. Setup before model selection. Review setup inspects the chosen artifacts and runtime.](../assets/manual/c-335.png)

Verify trust, the CT/HU declaration and applicable scientific warnings. Use **Review setup** before **Run selected cases**. Changes require renewed review. History lists Case, Input checkpoint, Status, Outputs and Reason. **Resume / retry selected rows** belongs to inference, unlike the job-level retry in Statistics.

Use **Review one case…** to inspect pending outputs and their coverage. **Keep pending** defers acceptance. **Reject pending case** can remove pending work. Confirm inspection before **Accept all reviewed outputs as new predictions**. Accepted content becomes a new checkpoint. Check saved names and label associations again.

[Choose accepted masks](study9903.md) · [Portable inputs](study9901.md)
