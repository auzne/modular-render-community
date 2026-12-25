# Modular Render Community

Official community repository for optional **packs**, **models**, **props**, **animations**, **scenes**, **prefabs**, **shaders**, **LUTs**, **themes**, **skyboxes**, and **audio** for [Modular Render](https://github.com/auzne/modular-render).

All content in this repository is **100% optional** and verified by automated Linux GitHub Actions workflows before entering the catalog.

## Feed URL (In-App Marketplace)

Modular Render ships with this feed preconfigured (enabled by default, fetched only when you open or refresh the Community Marketplace):

```text
https://raw.githubusercontent.com/auzne/modular-render-community/master/index.json
```

## How It Works

1. **`master` stays lightweight**: It contains only workflows, validator/indexer tools, documentation, per-user index shards (`indexes/<username>.json`), and the merged `index.json`. No binary assets live on `master`.
2. **Per-author branches (`user/<username>`)**: Every contributor's assets live isolated on their own `user/<username>` branch under `assets/<username>/`.
3. **Automated PR flow**:
   - Fork this repository and add your files under `assets/<your-github-username>/{packs,models,scenes,animations}/`.
   - Open a Pull Request targeting **`master`**.
   - `Validate PR` checks path ownership, allowed formats, executable blocklist, magic bytes, ZIP safety, and size limits using trusted code from `master`.
   - When validation passes, `Route and Auto-Merge Valid PR` automatically creates `user/<your-github-username>` (if needed), retargets your PR to that branch, and squash-merges it.
   - `Build Community Index` runs on `user/<your-github-username>`, updates `indexes/<your-github-username>.json` and `index.json` with SHA-256 checksums, and opens an auto-merging index PR to `master`.

See [COMMUNITY_GUIDELINES.md](COMMUNITY_GUIDELINES.md) for content & moderation rules (human rights, copyright, and NSFW marking), [CONTRIBUTING.md](CONTRIBUTING.md) for the step-by-step guide and metadata options, and [SECURITY.md](SECURITY.md) for the safety model.

## Maintainer Setup (GitHub Rulesets & Bot Token)

Version-controlled GitHub Repository Rulesets live in `.github/rulesets/`. After pushing `master` and authenticating with `gh auth login`, apply them with:

```bash
gh api --method POST repos/auzne/modular-render-community/rulesets --input .github/rulesets/protect-master.json
gh api --method POST repos/auzne/modular-render-community/rulesets --input .github/rulesets/protect-user-branches.json
gh api --method PATCH repos/auzne/modular-render-community \
  -f allow_auto_merge=true \
  -f allow_squash_merge=true \
  -f delete_branch_on_merge=true
```

> **Note on automated `index.json` PRs:** GitHub does not trigger downstream workflows (`validate-index`) from commits/PRs created with the default `GITHUB_TOKEN`. To enable fully hands-off merging of bot index PRs through the `protect-master` ruleset, create a fine-grained Personal Access Token (or GitHub App token) scoped **only** to this repository with `Contents: Read & Write` and `Pull Requests: Read & Write`, and save it as repository secret **`INDEX_BOT_TOKEN`**.
