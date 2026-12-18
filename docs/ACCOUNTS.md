# Optional accounts

Launch normally to work entirely locally. PiriView starts in **Local workspace (no account)** even if an account file exists. Open the account menu and choose **Sign in for collaboration** to see where to place the file. Cancel to stay local. Save work before changing sessions.

## Service operator

1. Use a separate Supabase project under your control. This client supports hosted project references. Review [the migrations](../supabase/migrations) and run them in filename order on an empty test project. Verify the profile policies, grants and exact team lookup with unrelated accounts. Restrict privileged access and set authentication throttling.
2. Configure email verification and the signup code template for the client's OTP flow. Test confirmation, email delivery, token refresh, disabled users and duplicate usernames with synthetic accounts.
3. Review and deploy [username-login](../supabase/functions/username-login/index.ts) with the [function configuration](../supabase/config.toml). The endpoint handles pre-login requests. Gateway JWT verification is disabled for this function. Its middleware requires a publishable key. Keep privileged keys and email resolution on the server. Confirm generic failure responses, rate limits, log redaction and cross-user privacy before enabling clients. Never place service credentials in the client or source tree.
4. Provide only the project reference and publishable client key to users. Reproduce the setup on a disposable test instance before handling real accounts. No service is provisioned by this source distribution.

## Desktop user

Copy [account.example.json](../account.example.json) to `account.json` in the application configuration directory indicated by the sign-in action. Create the directory if needed. Keep this file outside the checkout. Supply exactly two strings.

| Field | Accepted value |
|---|---|
| `project` | Your independent project's 20 lowercase letters or digits, without a URL |
| `publishable_key` | Its publishable key beginning with `sb_publishable_`, followed by 20–128 letters, digits, underscores or hyphens |

Select sign-in again. The desktop uses HTTPS to the configured project for authentication, profile and team queries. The operator and mail provider process account data. Collaboration uses project and assignment files. Sign-in does not upload image collections. Protect shared files separately. The optional keyring requires a working operating system credential store. Offline account access depends on an eligible saved session and local proof. It cannot confirm server-side revocation until reconnection. Sign out to return locally. Cancelled sign-in returns to local work.

## Identity and storage

PiriView retains its original internal Qt identifiers so that existing profiles remain available. The local profile, preferences, registry and runtime use a separate directory from accounts. Account identities depend on both service and user. Switching services or matching a username will not recover access to earlier projects. Keep the local identity seed (`local/identity.seed` under the application configuration directory) private and include it in protected profile backups. Losing the seed can prevent reopening local Batch projects. Never copy a seed to impersonate another profile.

Local projects cannot acquire team members by signing in. Create team projects while authenticated. Open protected work with the authorized identity. Explicit legacy migration requires additional proof and confirmation where supported. See [project access](PROJECT_FORMAT.md).

If your network administrator specifies a SOCKS proxy, add the HTTPX transport extra in the application environment with `python -m pip install "httpx[socks]>=0.28,<1"`. Use the administrator's network settings. If the optional client cannot initialize, the application returns to local work.
