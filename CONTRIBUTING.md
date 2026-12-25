# Contributing to Modular Render Community

Thank you for sharing your assets with the Modular Render community!

> **Required Reading:** Before submitting, please review [COMMUNITY_GUIDELINES.md](COMMUNITY_GUIDELINES.md). Content that violates human rights and unauthorized copyrighted assets are strictly forbidden, and any NSFW content **must** be explicitly marked with `"nsfw": true`.

## Step-by-Step Guide

1. **Fork** `auzne/modular-render-community` on GitHub.
2. **Place your files** inside your own namespace directory matching your exact GitHub username:
   ```text
   assets/
   └── <your-github-username>/
       ├── profile.json  # optional creator display name, bio, homepage, avatar
       ├── packs/        # .mrpack, .mranim
       ├── models/       # .glb, .gltf, .vrm, .fbx, .pmx, .pmd, .dae
       ├── props/        # .glb, .gltf, .fbx, .pmx, .pmd, .dae, .mrprefab.json
       ├── animations/   # .bvh, .vmd, .vpd, .mrpose.json, .mranim
       ├── scenes/       # .mrender
       ├── prefabs/      # .mrprefab.json (scene layouts, shot presets, pose presets)
       ├── shaders/      # .gdshader
       ├── luts/         # .cube
       ├── themes/       # .mrtheme.json
       ├── skyboxes/     # .hdr, .exr
       └── audio/        # .wav, .ogg, .mp3, .flac, .rhubarb.json
   ```
   Optional companion files allowed in any of the 11 folders:
   - Thumbnails: `<asset-name>.png`, `.jpg`, `.jpeg`, or `.webp`
   - Metadata sidecar: `<asset-name>.meta.json` (or `<asset-name>.<ext>.meta.json`)
   - Notes: `.md`
3. **Commit and push** to your fork.
4. **Open a Pull Request targeting `master`**.
   - Do **not** edit `index.json`, `indexes/`, `.github/`, `tools/`, or another user's folder.
   - CI will automatically validate your PR, create/retarget it to `user/<your-github-username>`, merge it, and publish it to `index.json`.

## Optional Metadata Sidecar (`<asset>.meta.json`)

For `.mrpack` and `.mranim`, metadata is automatically read from the embedded `manifest.json`. For standalone models, scenes, animations—or to override pack metadata—you can include a `<stem>.meta.json` file alongside the asset:

```json
{
  "name": "Stylized Cyberpunk Jacket Hero",
  "description": "Humanoid VRM character with hair SpringBones and facial expressions.",
  "version": "1.0.0",
  "license": "CC-BY-4.0",
  "tags": ["cyberpunk", "humanoid", "vrm"],
  "body_types": ["humanoid"],
  "dependencies": ["auzne/packs/starter-humanoid"],
  "nsfw": false,
  "content_warnings": [],
  "thumbnail": "cyberpunk_hero.png",
  "min_app_version": "1.0.0"
}
```

- **NSFW Marking**: If your asset contains NSFW / adult themes, you **must** set `"nsfw": true` (and optionally `"content_warnings": ["..."]`). Modular Render hides NSFW items by default.
- **Dependencies**: Optional array of catalog item IDs (`"<author>/<category>/<slug>"`) required by your asset. Pack dependencies inside `.mrender` and `.mrprefab.json` files are also auto-inferred when omitted.
- **Licenses**: You choose your own license for your assets (any string such as `CC0-1.0`, `CC-BY-4.0`, `MIT`, or custom terms). Leaving `license` omitted displays `Unspecified` in Modular Render. Do not upload copyrighted third-party assets without redistribution rights.
- **Updating an asset**: Simply replace the file in a new PR (and bump `version` in `manifest.json` or `*.meta.json`). Modular Render automatically detects newer versions and offers one-click updates.
- **Removing an asset**: Open a PR deleting the file(s) from your `assets/<your-github-username>/` folder.

## Validation Limits & Rules

- **Max single file size**: `25 MB`
- **Max total added/modified size per PR**: `50 MB`
- **ZIP archives (`.mrpack`, `.mranim`, `.mrender`)**:
  - Max uncompressed size: `100 MB`
  - Max compression ratio: `20:1`
  - No encrypted entries, symlinks, path traversal (`..`), or nested executables/scripts
  - `.mrpack` / `.mranim` must include a valid `manifest.json` at archive root
- **Blocked everywhere**: Executables, native libraries, scripts (`.exe`, `.dll`, `.so`, `.dylib`, `.sh`, `.bat`, `.ps1`, `.py`, `.js`, `.cs`, `.gd`, `.wasm`, `.mrplugin`, etc.), hidden dotfiles, and symbolic links.
