# Animation Tool Kit (ATK) Toolbar

Animation Tool Kit (ATK) Toolbar is a dockable Maya toolbar that installs and launches a curated set of animation, rigging, viewport, and pipeline tools.

Version **1.1.40** adds the **Workspace** window: save toolbar set-ups as
named workspaces (Full, Compact, Minimal or your own), dock the bar above or
below the Time Slider, shelf, status line or viewport, or float it, and pick
the alignment, rows, icon size and which groups, tools and buttons show. The
Full layout now uses two rows, and the bar grows or shrinks to fit its rows
and icon size. **Temp Pivot** is rebuilt: a temporary pivot handle the
selection turns around, with nothing left in the scene. 1.1.39 added **ATK
Search** (run any ATK tool or action by name, with hotkeys and shelf
buttons) and Mirror Pose's **Blend to Mirror**. 1.1.38 fixed the
Arc Tracer window's close button. 1.1.37 added, in **Temp Controls**, an **Object** space plus
**Grab** and **Release** to change a temp control's space mid-shot (a hand
picking up a prop and putting it down), redesigned **Tangent Tools** (with
Break, Unify and Unify to Default), **Inbetweener** and **Arc Tracer**
windows, and an Arc Tracer trail list to show, hide or delete single
trails. It keeps everything from 1.1.36:
Temp Controls, Key Edit, Tumble Around Selection, the Bounce, Flow and Cycle
Match tangents, Pull / Push, the Reset Tool's All Channels and Whole
Character, and the collapsible, pinnable toolbar.
See [release notes](Animation_Tool_Kit_v1.1.40_Release_Notes.md).

For an existing video, use **Output → Destination → Force overwrite existing
output**, or choose a different filename. Failed encoding preserves the old video.

Video export requires an FFmpeg build with the chosen codec; **libx264** is the
recommended H.264 software fallback on Windows, macOS, and Linux. Choose the
executable in Settings. Maya itself and a working viewport are required to capture.

## Toolbar layouts

Open the toolbar's **Settings → Layout** tab. Changes show on the toolbar
straight away.

- **Full**: every tool, as in earlier versions. This is the default.
- **Most used**: the tools you use most (10 by default) and a **More** button
  with the rest. ATK counts tool clicks, quick actions, right-click actions and
  Timeline Ticks colours. **Reset usage** clears the counts.
- **Custom**: tick the tools to show and drag them into your order.
- **Grouped**: one button per group that opens a small strip of its tools.
  Tick a group to keep its tools on the bar instead.
- **Expert mode** (with any preset): smaller icons, tighter spacing, no
  separators. Tooltips stay.
- **My groups**: your own named groups of tools, for Custom and Grouped.
- **Rows / columns**: 1–3 rows on a top or bottom bar, columns on a side bar.
- **Alignment** and **Icon size** (Small by default).
- **Export… / Import…** a layout file, and **Reset layout** to go back to Full.

The gear button's right-click menu also has a **Layout** submenu for quick
switching.

## What the installer does

When you drag-and-drop `install_atk_toolbar.mel` into Maya, the installer:

- Copies the `atk_toolbar` Python package into your Maya user scripts directory.
- Copies tool scripts from `animation tool kit scripts/` into your Maya user scripts directory.
- Copies tool icons into your Maya user icons directory.
- Adds an **ATK** shelf button to launch the toolbar.
- Launches the toolbar immediately after install.

## Folder layout for distribution

Keep these items side-by-side in the same folder before sending to users:

- `install_atk_toolbar.mel`
- `atk_toolbar/`
- `animation tool kit scripts/`

For **User Directory Check**, the installer first looks for:

- `animation tool kit scripts/User-Directory-Check/user_directory_check_icon.png`

If that file is missing, it falls back to:

- `icon/user_directory_check_icon.png`

## Installation steps (for artists)

1. Open Maya.
2. Drag `install_atk_toolbar.mel` from Explorer/Finder into the Maya viewport.
3. Wait for the install confirmation dialog.
4. Use the new **ATK** shelf button to open the toolbar.

## Notes

- **Tangent Tools** batches large timeline and Graph Editor selections.
  Flow loads the bundled Python command `atk_flow_command.py` on demand for
  large edits with many distinct angles. If Maya cannot load it, Flow uses
  standard commands, which can take longer. The scene uses ordinary Maya curves.
  Weighted tangent changes undo together across the affected curves.

- **Timeline Ticks** offers eight colours and five visual labels, including
  Breakdown and Secondary Breakdown. Labels leave Maya key types unchanged.
  Closing the window keeps the marks visible. They follow key moves, deletions
  and undo while tracking is active. Open the window from the palette menu
  in the timing group. See its
  [usage and limitations](animation%20tool%20kit%20scripts/Timeline_Ticks_1_0_0/README.md).

- **Key Cleanup** removes redundant keys, static channels, sub-frame keys and
  Euler flips on the selection or the whole scene. It's in the timing group. See its
  [usage notes](animation%20tool%20kit%20scripts/Key_Cleanup_1_0_0/README.md).

- **Stagger Keys** offsets keys across a selection in selection order, to block
  in overlap on tails, spines and fingers. It's in the timing group. See its
  [usage notes](animation%20tool%20kit%20scripts/Stagger_Keys_1_0_0/README.md).

- **Walk Off Node** turns a treadmill walk cycle into a walk that travels. It keys
  the IK feet, hands and waist where they really are in world space, removes the
  base / layout node's slide and the cycle, so the character walks off the node.
  It's in the timing group, and also opens from **Xform Copy Paste**. See its
  [usage notes](animation%20tool%20kit%20scripts/Walk_Off_Node_1_0_0/README.md).

- **Animation Tweaker** sculpts corrections onto animated meshes after the skin
  and keys them as static, pulse or pose-to-pose tweaks. It also has Inflate,
  Relax, frame-baked effects (Smooth Motion, Stick to Surface, Push Out, Pin to
  World), a surface-riding handle, production utilities and cache versions.
  It's in the rigging group. Every tweak is a target on one blendShape per mesh,
  so nothing else is left in the scene. See its
  [usage notes](animation%20tool%20kit%20scripts/Animation_Tweaker/README.md).

- The installer copies files into Maya user preference/script locations (per-user install).
- If a tool file or icon is missing, Maya will show a warning and continue installing the rest.

## Installation complete dialog (maintainers)

After installing, the installer opens an "Installation complete" window with
the version, release date and this version's release notes
(`Animation_Tool_Kit_vX.Y.Z_Release_Notes.md`, copied into the installed
`atk_toolbar` package), plus links to the GitHub release notes and
[shepstone.ca/software](https://shepstone.ca/software). Right-click the
toolbar's gear button and choose **What's New** to open it again. For each
release, set `__release_date__` (YYYY-MM-DD) next to `__version__` in
`atk_toolbar/__init__.py`.

## Gumroad release updates (maintainers)

Publishing a GitHub release runs
[`.github/workflows/gumroad-release.yml`](.github/workflows/gumroad-release.yml),
which updates the [Gumroad product](https://shepstone.gumroad.com/l/animation-tool-kit)
through the Gumroad API. The release job in `playblast-tests.yml` calls it
directly when it publishes a new release, reading the tag from
`atk_toolbar/__init__.py`, so nothing extra needs editing per release:

- **Description:** every `Version X.Y.Z` / `vX.Y.Z` is set to the new version,
  and the "What's new" section is replaced with the release notes (the release
  body, or `Animation_Tool_Kit_vX.Y.Z_Release_Notes.md` when the body is empty).
  The section is found by its `<!-- atk-changelog:start/end -->` markers, then
  by an h2 or h3 starting "What's new" (up to the next heading of that level),
  and is otherwise added at the top. Release-tag links (`ATK_X.Y.Z`) are bumped.
- **Download:** the release's `AnimationToolKit_vX_Y_Z.zip` is uploaded and
  replaces the previous `AnimationToolKit_v*` ZIP. Other files stay, and
  content pages that embed the old ZIP are pointed at the new one.
- Pre-releases are skipped. If any step fails, the workflow opens an issue
  with the steps to finish it by hand in the Gumroad editor.

One-time setup:

1. In Gumroad, open **Settings → Advanced → Applications**, create an
   application (any name; the redirect URI can be `https://localhost`), then
   click **Generate access token**. The token can edit your products, so keep
   it private.
2. In GitHub, open **Settings → Secrets and variables → Actions → New
   repository secret**, name it `GUMROAD_ACCESS_TOKEN` and paste the token.
   Never commit the token.
3. Optional repository **variables** on the same page:
   `GUMROAD_PRODUCT_ID` (defaults to the `animation-tool-kit` permalink) and
   `GUMROAD_UPDATE_FILE=false` to update only the description, and
   `GUMROAD_OLD_FILES=keep` to add the new ZIP without removing older ones.
4. Test it: **Actions → Update Gumroad product → Run workflow**, enter the
   current tag (for example `ATK_1.1.29`) and keep **dry run** ticked. The run
   summary shows the new description and which file it would replace, without
   changing Gumroad. Untick dry run to apply it.
