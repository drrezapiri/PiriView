# 136.1   Select a trainable configuration

**Tutorial 13 · Set up one fit.** Use the saved Signal baseline study and the qualified engine from [installation](aiinstall.md). Open **Training Setup**. This list describes models to train. It is separate from the library of trained predictors.

![Figure 444. Training Setup before a usable configuration is available. Engine availability controls the choices.](../assets/manual/a-settings.png)

1. Choose **Model configuration**. Check the engine and state alongside the name. Use **Open AI Engines** to resolve missing support. Begin with the supported full-resolution selection for this exercise.
2. Save the choice. When available, **Discover configurations** asks the engine to generate plans without running training or full preprocessing. Read the resulting options for this Dataset.
3. Review **Workspace**, **Epochs**, **Fold plan**, **Device** and **Batch size**. Expand **Advanced** for the controls on the following pages.

Expect the selection to identify one compatible configuration. If no eligible row appears, check the task and engine first. A name in a plan or in an external model folder does not by itself enable training.

[Reuse preparation or request another revision](aireuse.md) · [Compare networks on the same case](aiconfigkind.md)
