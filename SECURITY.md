# Security Policy

## Automated Safety Model

1. **Read-only PR validation**: `Validate PR` executes `tools/validate_contribution.py` directly from the trusted `master` branch with read-only permissions. PR files are treated strictly as passive data—nothing from a PR is ever executed, imported, or compiled.
2. **Namespace isolation**: Contributors may only add, modify, or delete files inside `assets/<their-github-username>/`. Assets are never merged into `master`; they live on isolated `user/<username>` branches.
3. **Content inspection**: Every contributed file is checked against per-directory extension allowlists, executable/script blocklists, file magic bytes, and ZIP archive guards (path traversal, symlinks, compression ratio, uncompressed size, nested executable headers).
4. **Client-side verification**: Modular Render independently verifies each downloaded file's **SHA-256 checksum** against `index.json` and runs a pure-C# archive/header validator before installing it into the user's library.
5. **No code plugins here**: `.mrplugin` files are explicitly blocked from this repository because plugins require opt-in trust pinning and code review.

## Reporting Malicious or Infringing Content

If you discover a malicious file, broken archive, or copyright issue in the community catalog, please open a GitHub Issue or contact the repository maintainer (`auzne`) directly with the asset `id` and branch path so it can be removed promptly.
