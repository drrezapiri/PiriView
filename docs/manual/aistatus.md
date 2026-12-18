# 127.2   Interpret readiness and disabled actions

**Tutorial 2 · Decide what is ready.** Use the selected row in **AI Engines…**. Read **Status**, **Version**, **Usable devices** and **Installation** from left to right. Unknown and Not qualified convey missing evidence.

| Status | Interpretation and next step |
|---|---|
| Not installed | Choose a managed install or register an existing environment. |
| Installing… or Qualifying… | Work is active. Wait for the row to refresh before making changes. |
| Registered or Needs setup | Check the interpreter and current device evidence. A registration alone cannot run a job. |
| Ready | At least one device is usable. Check the exact name. |
| Ready with warning | A device check reported a problem. Review Details and select a usable device. |
| Broken / qualification failed | Inspect the command files, fingerprint, last error and any partial install before repairing. |
| Unavailable | The registered interpreter is missing. Inspect ownership before using Re-link installation…. |

![Figure 421. Lifecycle commands in the initial state. The unavailable actions are dimmed.](../assets/manual/a-buttons.png)

**Install** requires no configured environment. **Remove / Unregister…** needs a registration. **Diagnose / Test** requires an available installation and checks the framework and devices. Busy work can disable changes. A missing model cannot be repaired by reinstalling an already usable engine.

[Open AI Engines and identify the controls](aiengines.md) · [Match the framework to the task](aienginekind.md)
