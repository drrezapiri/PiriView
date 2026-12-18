# 127.4   Install the managed environment

**Managed route.** Use a writable local destination and an internet connection permitted to reach the package indexes. The desktop’s Windows runtime supplies a Python base for environment creation. You need neither a separate Anaconda installation nor a system Python for that packaged route. The AI packages download separately.

1. Choose **AI → AI Engines… → Local nnU-Net → Advanced**. Leave **Install directory** empty for the default or choose **Browse…**. Select a dedicated empty directory with an absolute path and no linked ancestors.
2. Choose **Package variant**. Use CPU for a first setup without NVIDIA hardware. Confirm the destination before **Install**.
3. Follow **Install AI engine**. Expect Creating Python environment, Installing PyTorch, Installing nnU-Net and then qualification. Download sizes are shown as unknown. Leave space for package caches and working files.

![Figure 422. The blank directory field selects the managed location. Browse only if you need a different dedicated folder.](../assets/manual/a-destination.png)

The default location is **ai/engines/local_nnunet** under the [configuration folder](aifiles.md). A writable per-user destination usually avoids elevation. Institutional policy, proxy settings or protected folders can still require help.

For source launches, managed setup checks CPython 3.11–3.13 and needs venv and pip. Follow the [desktop requirements](requirements.md) as well. A frozen launcher can be refused.

[Match the framework to the task](aienginekind.md) · [Read the installation record and recover](ailogs.md)
