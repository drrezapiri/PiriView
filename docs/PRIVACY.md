# Working with sensitive data

**Use synthetic examples for support, demonstrations and contributions.** Local processing still leaves files on the computer. Choose approved storage and access controls before opening real research data.

| Activity | Where to check |
| --- | --- |
| Local work | The viewer can open and process local images without signing in. Protect the workstation, configuration folder, keyring, temporary directories and backups. Shared logins can expose another user's work. |
| Optional sign-in | [Configured accounts](ACCOUNTS.md) use HTTPS for authentication, profile and team queries. Signing in does not upload image collections. Account and email providers process account data. Protect collaboration packages separately. |
| Projects | [Projects](PROJECT_FORMAT.md) can retain paths, identifiers, annotations, masks and derived information. Keep original files and the protected local identity backup separate. Never share the identity seed. |
| Temporary work | Rendering and workers can stage volumes, masks and state in temporary storage. A failed job can leave residual files. Close active workers before approved cleanup and check whether backups or sync tools copied the files. |
| AI | Engine setup contacts package providers. Independently installed code can access local files and networks. Inspect origins, permissions, cache locations and model terms. Treat weights, logs and prediction folders as potentially sensitive. |
| Exports | Review headers, pixels, overlays, burned-in text, free-text notes, filenames, spreadsheet properties and every video frame. Verify the destination and recipients before exporting or sharing. A format conversion does not establish anonymity. |
| Diagnostics | Keep diagnostic ZIPs, traces and raw logs private. Reproduce with the [synthetic case](QUICK_START.md) and share only the minimal reviewed error text. Remove paths, tokens, machine identifiers and institutional details. |

External links open a browser. Offline viewing does not guarantee network isolation of the whole computer or installed extensions. Verify local policy and data handling before use. Follow [confidential reporting guidance](../SECURITY.md) for suspected vulnerabilities.
