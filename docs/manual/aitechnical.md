# 129.2   Understand interpreter and setup controls

Two similar names lead to different tools. In **AI Models…**, **Check AI setup…** opens the engine manager. Where the prediction dialog offers **AI engine setup…**, it opens **AI setup check**.

![Figure 427. The setup panel separates communication, software, CPU, GPU and model readiness.](../assets/manual/a-setup.png)

**Configure…** exposes interpreter controls. **Check AI setup** sequences connection, software and CPU checks on a trusted interpreter. A GPU or model row may remain unchecked after success.

![Figure 428. Technical controls in the prediction setup panel. Select the interpreter executable here.](../assets/manual/a-interpreter.png)

With **Show technical details**, use **Browse…**, check the explicit trust statement and **Save interpreter** only for the intended profile. **Diagnostic echo** checks communication. **Probe runtime** reads package information. **Qualify CPU runtime** imports the framework and exercises CPU arithmetic. **Cancel diagnostics** requests cancellation. Closing the window leaves session-owned jobs under application control.

Use the engine manager for installation and registration. The advanced path can change which executable a profile trusts. Recheck it if the file changes. Interpreter trust does not establish trust in a model.

[Register a trusted environment](aiexternal.md) · [Resolve installation and device problems](aienvfix.md)
