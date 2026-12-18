# 155.4   Freeze, apply and report

11. With compatible completed fits, review the candidate, exact folds, postprocessing and intended use. Register a named model version following [Tutorial 17](airegister.md).
12. Freeze that version. Open only now the separate HeldOut cohort for final application. Use [single-case](aiguided.md) or [Batch inference](aibatch.md) on suitable sources, preserving failed and rejected cases.
13. Inspect each output. Preserve raw predictions before creating assisted edits. Document who reviewed each case and what reference information was visible.
14. Compare original predictions to independent labels. Without a fitted model, practise on **Batch/Cases** using [Tutorial 23](aieval.md) instead. These are different subjects and simulated outputs. Never combine their results with the intended experiment.
15. Retain the [comparison exports](aiexcel.md) and their exact study identities. Keep per-label denominators and missing reasons.
16. Save the final inference package and separately retain the training tree needed for continuation.
17. On a second computer follow [the transfer exercise](aitransfer.md). Record the new engine and device independently.
18. For a second compatible model use [the independent design](aiparallel.md) or a justified [plane dependency](aidependent.md). Freeze that new revision. Comparing a redesigned workflow on the same exposed holdout is development work. Reserve another independent cohort for a new final estimate.

[Prepare the five fits](aistudyfit.md) · [Keep the methods reconstructible](aichecklist.md)
