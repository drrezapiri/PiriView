# 152.6   Replace components without changing history

![Figure 484. A change from centroid to extent midpoint in the unsaved shape design. The display name also changed. Neither model is installed in this example.](../assets/manual/a-config.png)

1. Compare **Keep v…** with any **Use v…** alternatives on each stage. Hover to inspect the full reference. The selector shows version and digest prefix. Replacement must use an eligible installed version of the same package and component.
2. Choose the intended replacement separately wherever that component occurs. Recheck channel, anatomy, label vocabulary, selected-plane assumptions and output geometry.
3. Press **Save** for a new child revision. **Cancel** leaves the parent unchanged. Read any preparation error against the named stage and repair the actual package before retrying.

Read l4.workflow.json beside l3.workflow.json. Revision 2 names revision 1 as parent and requests L4. The L3 training limitation remains. Reusing the same model on a different level requires its own scientific rationale. Changing a parameter does not retrain the component.

If the structure itself must change, prepare a separately reviewed definition with updated nodes, edges and outputs. A replacement menu cannot add an unrelated model or remove an operation.

[Change parameters in a child revision](aieditor.md) · [Adapt a definition to installed components](aistructure.md)
