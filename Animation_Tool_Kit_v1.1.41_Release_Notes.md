# Animation Tool Kit 1.1.41

Retiming a long shot and changing tangents on dense curves are faster in this release.
Timeline Ticks also gains a **Secondary Breakdown** label and four more colours.

## Timeline Ticks

- Mark a key as **Breakdown** or **Secondary Breakdown** (violet **SB**) without changing how Maya retimes it. All five labels are visual only. Existing native breakdown flags stay as they are, including flags set by previous versions.
- Choose from eight colours in the window or toolbar menu. Violet, orange, cyan and pink join yellow, red, blue and green.
- Close the window and the marks stay visible and follow key edits. Use **Hide Coloured Marks** to hide them temporarily. **Clear All Marks** asks for confirmation in interactive Maya.
- Choose **Auto** to use a highlighted range or the current frame. Right-click **Show coloured marks** to see all labels at the current frame.
- Clearing unmarked keys leaves the undo queue alone. Overlay polling pauses during modal dialogs and scene loading.

## Add/Remove Inbetweens

- Range shifts move each key once, even when it crosses the end of the highlight.
- Key Spacing groups matching moves and checks for collisions with unselected keys before editing.

## Tangent Tools

- Auto Spline (Legacy), Linear, Stepped and Bounce now batch large edits. Gaps in Graph Editor selections stay intact.
- Break and Unify preserve mixed handle locks on undo. Weighted tangent changes undo together across affected curves.
- Flow uses a bundled Maya Python command for large edits with many different angles. If the command is unavailable or the curves are referenced, Flow uses standard Maya commands. Scenes contain ordinary Maya curves.

## Install and compatibility

Extract the entire ZIP, drag `install_atk_toolbar.mel` into Maya's viewport and restart Maya after upgrading.
Update everyone sharing a scene before saving Secondary Breakdown or the new colours. Older Timeline Ticks versions cannot read those annotations.
