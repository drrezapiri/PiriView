# 129.1   Register a trusted environment

**Tutorial 5 · Use an existing installation.** Obtain the actual environment directory from its administrator. Executing a Python interpreter can execute third-party code. Proceed only with a trusted installation.

1. Finish active jobs. If necessary remove a different managed environment after protecting its contents. Choose **AI → AI Engines… → Add existing installation…**. A missing registration path may change the button to **Re-link installation…**.
2. In **Select existing Python engine environment**, choose the environment root. The resolver looks for python.exe, Scripts/python.exe or bin/python. Do not select the model directory.
3. Check the path in **Register existing installation**. Answer Yes only if you trust the interpreter and packages. Wait for registration and review **Details**.

![Figure 426. The technical panel includes runtime, source and installation information. This example precedes registration.](../assets/manual/a-details.png)

The environment must supply nnUNetv2_plan_and_preprocess and nnUNetv2_train for the same interpreter. A Conda environment can work if its layout and commands are compatible. For manual Windows setup from source, see [the CPU environment commands](../INSTALLATION.md). PiriView does not enumerate every environment on disk. Repair missing commands in the external environment before trying again.

[Separate the driver, runtime and toolkit](aipackages.md) · [Understand interpreter and setup controls](aitechnical.md)
