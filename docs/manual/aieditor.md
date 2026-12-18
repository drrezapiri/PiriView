# 152.5   Change parameters in a child revision

Select the installed workflow revision and click **Duplicate / configure…**. The editor identifies the immutable parent. Enter a nonempty **Display name** up to 512 characters. Changing this name does not change the anatomical target.

![Figure 483. Genuine configuration dialog with an unsaved teaching design. The two unresolved model references illustrate the form only. The names Structure and Rule come from this design.](../assets/manual/a-workflow.png)

The editor derives each control from the declared parameters. An enum gives a list of choices. A boolean gives a checkbox. Integers and decimal numbers use the declared bounds if present. The editor fallbacks are ±2,147,483,647 for integers and ±10¹² for numbers with six decimals. Text is limited to 4,096 characters. The operation can impose stricter constraints.

In the supplied lumbar example expect **Target Label** and **Slice Rule**. The node references $target_label and $slice_rule. Preserve the dollar sign for a parameter reference. A literal value does not create an editable field. Review the intended population before changing any level.

[Calculate the chosen plane by hand](aiplane.md) · [Replace components without changing history](aiversion.md)
