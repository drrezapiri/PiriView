# Security and privacy

**Do not post a vulnerability in a public issue or pull request.** Use the [confidential route](#confidential-vulnerability-reports) below. See [privacy guidance](docs/PRIVACY.md) for projects, exports, temporary files and diagnostics.

## Which versions to report

Include the exact version from About PiriView or the source commit. Report suspected problems even if you are unsure which versions are affected. Review focuses on the current source and the latest public release when available. There is no guaranteed maintenance period or backport schedule.

## Ordinary bugs

When available, use [GitHub Issues](https://github.com/drrezapiri/PiriView/issues/new) for ordinary bugs only. Describe the software version, platform, expected behavior and a minimal synthetic example. Never submit patient data, identifiable screenshots, credentials or sensitive project files.

## Confidential vulnerability reports

The designated channel is **GitHub private vulnerability reporting** when enabled. Never disclose suspected vulnerabilities through public issues, discussions or pull requests.

Use a short, descriptive title that omits private details. For upstream components, identify the component and the affected PiriView build so reports can be coordinated privately.

1. Visit [PiriView security advisories](https://github.com/drrezapiri/PiriView/security/advisories). Verify the repository owner and name.
2. If **Report a vulnerability** is available, use that private form. If the button is absent, keep the details private and wait for an enabled channel. Do not send sensitive details through another route.
3. Include the affected version, platform, impact and a minimal synthetic reproduction. Omit medical data, screenshots containing identifiers, credentials, project files, checkpoints and unredacted logs.

The availability of the private form depends on repository settings. Check for the button before sending anything. Keep confidential institutional information and private links out of reports, including private reports.

Expect follow-up in the private thread. The maintainer may ask for clarification, assess affected versions and coordinate a fix and disclosure there. Review time varies. There is no guaranteed response or remediation deadline. Keep the report private during coordination.

## Protect your workspace

- Protect the operating system account, application profile, keyring, temporary storage, backups and project files. Use separate OS accounts on shared systems. Project role checks cannot secure files against a user who can read or rewrite them directly.
- Open only trusted projects and models. Checkpoint loading can execute code. A worker is outside the UI process but runs with the user's permissions.
- Use only an independently administered [account service](docs/ACCOUNTS.md). Limit server permissions and logs. Review offline access policies. Sign out before giving another user access. If a device is lost, revoke sessions and protect shared storage independently.
- Inspect image headers, annotations, pixel content, logs, exported names and attribution before sharing. Synthetic examples are preferred. Avoid automatic syncing of sensitive workspaces. Treat diagnostics and temporary render directories as sensitive. They may include paths, image snapshots or system details, especially after an interrupted session. Share only a minimal synthetic reproduction and reviewed, redacted excerpts.
- Verify dependencies and engine packages before installation. Report suspected supply-chain problems along with the exact package version and hash.

### Maintainer checklist for public launch

When the public repository is available, choose **Settings → Security and quality → Advanced Security → Private vulnerability reporting → Enable**. See [GitHub’s instructions](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability). Assign a maintainer to monitor private advisories and verify that an external reporter can reach **Report a vulnerability** on the advisories page. Confirm the repository links and monitoring arrangements before announcing the channel. If the form cannot be enabled, provide a verified, monitored private alternative before inviting reports.
