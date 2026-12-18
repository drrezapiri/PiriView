# 160.1   Distinguish local work from sign-in

Launch normally. **Local workspace (no account)** is a working identity. Local files, Help, measurements, segmentation, local Batch projects and authorised local AI workflows can be used without creating an account.

| Situation | Identity and access |
|---|---|
| Standalone project | Creator and author metadata record provenance. They do not form an access list or encrypt the file. Protect it through storage permissions. |
| Local Batch project | Access can depend on the creating local identity. A new profile with the same display name cannot assume ownership. |
| Protected team project | Use the correct service and authorised account. The project role determines permissions. Simply signing in cannot convert a local project to a team project. |
| Reviewer assignment | Open the supplied package through **File → Open Assignment…** as the intended recipient. A different user cannot take over by copying the file. |

**Switching.** Save and close active work. Select **Account → Sign in for collaboration…** locally or **Sign out to local workspace** when signed in. Ctrl+Shift+L follows the current session. At a workspace prompt, Save preserves work if successful, Discard abandons current changes and Cancel stays. Check the session indicator after switching. Preferences, model lists and runtime settings can differ between profiles.

[Sign-in requirements](signin.md) · [Protect local access](profilebackup.md)

[159.4   Move a study without losing its sources](../manual/relocate.md) · [160.2   Use an independently configured account](../manual/signin.md)
