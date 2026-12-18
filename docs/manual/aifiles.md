# 126.2   Find the records that belong together

Use **AI Engines… → Details** to locate the active interpreter. In this chapter the configuration folder means the application-specific directory chosen by Qt AppConfigLocation. Existing profiles can retain older directory names. Use the actual registered location when backing up.

| Location | Contents and reason to keep it |
|---|---|
| ai/engines | registrations.json and, by default, the local_nnunet environment. A custom installation can be elsewhere. |
| ai/runtime | runtime.sqlite3, ownership information and jobs. Configuration and trust are tied to the active profile and interpreter. |
| ai/packages | Registry-managed copies of imported artifacts. The ai folder also holds registry.sqlite3, profiles, staging and trash. |
| Dataset storage | Published portable inputs, experiment definitions and associated working areas. Keep the Dataset version together with its companions. |
| Training output | Converted data, plans, preprocessing, fold results, checkpoints and logs. An exported inference package is insufficient for recovering all of this. |
| Project or Batch case | Images, annotations or references and accepted results. Keep the original sources and save edits explicitly. |

The AI environment is independent of the desktop installation. An application update can leave old files present while changing compatibility. Reopen the correct profile, inspect the registration and retain original packages outside managed storage.

[Trace the local data flow](ailocal.md) · [Read a worker request and its result](aiworkers.md)
