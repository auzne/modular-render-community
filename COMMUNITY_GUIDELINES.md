# Modular Render Community Guidelines

This repository is a shared, open catalog of optional assets for Modular Render. Every contributor and participant must follow these guidelines to keep the community safe, lawful, and welcoming.

## 1. Human Rights & Zero-Tolerance Policy

Content that violates human rights is **strictly prohibited** and will be rejected or removed immediately without exception. This includes, but is not limited to:

- Hate speech, harassment, discrimination, or incitement to violence against individuals or protected groups.
- Content depicting, promoting, or facilitating non-consensual harm, abuse, exploitation, or illegal acts.
- Extremist propaganda or symbols intended to intimidate or demean others.

## 2. Copyright & Intellectual Property

**Copyrighted and unauthorized third-party assets are strictly forbidden.**

- You must be the original creator of every file you submit **or** hold explicit written permission / a compatible redistribution license from the rights holder.
- Do **not** upload ripped game models, extracted commercial animations, paid asset-store bundles, or fan-ripped copyrighted characters without valid redistribution rights.
- Clearly declare your chosen license in `manifest.json` or `<asset>.meta.json` (or leave it omitted if unspecified; you retain full ownership of your original work).

## 3. NSFW / Adult Content Marking

NSFW / adult content is permitted **only** when it complies fully with Sections 1 and 2 (lawful, respects human rights, and contains no unauthorized copyrighted material) **and** is **properly marked**:

- Set `"nsfw": true` in the asset's `<asset>.meta.json` (or embedded `manifest.json`).
- Optionally include `"content_warnings": ["..."]` (for example, `["nudity"]` or `["gore"]`) so users know what to expect.
- In Modular Render, **NSFW community content is hidden by default** unless a user explicitly enables it in **Settings → Community**.
- Submitting unmarked NSFW content is a violation of these guidelines and will be rejected or removed.

## 4. Technical Safety

- Never include executables, scripts, native binaries, `.mrplugin` code archives, symlinks, or disguised payloads.
- Follow the directory layout and size limits documented in [CONTRIBUTING.md](CONTRIBUTING.md).

## 5. Reporting Violations

If you encounter any asset that violates human rights, infringes copyright, contains unmarked NSFW content, or poses a security risk, please open a GitHub Issue or contact the repository maintainer (`auzne`) directly with the asset `id` and branch path for prompt removal.
