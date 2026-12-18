# 132.2   Protect identity and balance rare classes

**Repeated examinations.** Suppose one person contributes a baseline CT and two follow-ups. Giving these cases different acquisition names is useful. Treating them as three independent subjects leaks patient information. Assign one patient/group ID before publishing. Keep all derived images and corrections on that side of every split.

**Grouping** prevents linked cases from separating. PiriView protects recorded patient identity as well as a selected grouping field. Cases sharing either key can form a larger linked group. Empty or incorrect IDs cannot establish independence. Reconcile cross-site pseudonyms separately.

**Stratification** attempts to distribute categories. Use a categorical or boolean case field, such as a predefined acquisition group. If only three independent groups contain a rare class, a five-fold plan cannot put one in every validation partition. Check positives per class and group, not just total rows.

**External evaluation.** A random ten-case holdout from the same source is internal testing. To study generalization, reserve institutions, devices or time periods outside development. Fit preprocessing choices and select thresholds without consulting that cohort. Never move difficult test cases into training after observing their errors and then reuse the same test estimate.

[Separate development and independent testing](aisplit.md) · [Navigate the eight stages](aiopen.md)
