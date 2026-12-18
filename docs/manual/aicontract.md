# 151.2   Read the execution contract

**Input.** The executable workflow has one original 3D CT input. The reviewed engine must be available for every model. Mixed-engine execution is unavailable. The same source can feed several compatible destinations.

**Nodes.** Up to eight nodes, with at least one model inference operation. Version 1 of **model.infer** invokes the component’s declared prediction with an empty node-parameter object. Version 1 of **geometry.select_label_slice** selects an original CT plane using a 3D labelmap. No user Python command, arbitrary crop, mask multiplication or branching expression runs from the manifest.

**Edges.** An edge links a named output to a named input. Multiple recipients may use the same source. Each destination input has only one source. Required ports must be connected and no route may return to its starting point. The executor takes the first ready node in declaration order, completes it, then looks for the next. Independent stages are still sequential.

**Outputs.** Declare at least one labelmap. Selected planes can also be recorded. Up to 16 outputs and a 512 KiB review description are supported. This bound concerns metadata, not image size. A scientifically meaningful intermediate mask must be declared as an output if the reader needs to inspect it after success.

[Distinguish a workflow from an ensemble](aipipeline.md) · [Begin with a one-component workflow](aicreate.md)
