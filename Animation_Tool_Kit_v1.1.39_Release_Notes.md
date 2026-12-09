# Animation Tool Kit 1.1.39 — ATK Search and Blend to Mirror

Find and run any ATK tool or action by typing its name, and give any of them
a hotkey or a shelf button. Mirror Pose adds Blend to Mirror, and Maya no
longer crashes on quit because of the toolbar.

## ATK Search

- **Open it**: the new magnifier button next to the gear on the toolbar, or
  the gear's right-click menu -> **ATK Search...**. Give **ATK Search** itself
  a hotkey to open it from anywhere.
- **Type a few letters** of a tool, a button or a right-click action:
  `bounce`, `trail`, `reset whole`. Words can be in any order and letters
  can be skipped (`trcr` finds Arc Tracer). About 120 commands are listed:
  every tool, every tool button's click, every fold-out button and every
  right-click menu action.
- The rest of the best match shows in grey: **Tab** (or the Right arrow)
  takes it.
- **Up / Down** pick a command, **Enter** runs it and closes the window,
  **Ctrl+Enter** runs it and keeps the window open, **Esc** closes it.
- With nothing typed, the window shows the commands you ran last, then every
  tool.
- The panel on the right shows the command's icon, tool, description and
  hotkey, with **Run**, **Set Hotkey...** and **Add to Shelf**.

## Hotkeys for any ATK command

- **Set Hotkey...** opens a small window: press the keys you want. If Maya
  or another command already uses them, it says which one before you assign.
- Maya's own hotkey set, Maya_Default, cannot be changed. The first time you
  assign a hotkey while it is in use, ATK makes a copy called
  **ATK_Hotkeys** and switches to it, so all your other keys stay the same.
- **ATK Hotkeys** (the **Hotkeys...** button in ATK Search, or right-click
  the search button) lists every command with its hotkey, with a filter and
  **Show Only Commands With Hotkeys**. Double-click a command to set its
  hotkey.
- The hotkeys run named commands in Maya's Hotkey Editor, under
  **Custom Scripts**, so they also show up there.

## Add to Shelf

- **Add to Shelf** puts a button for the command on the shelf you have open,
  with the command's icon (and its initials for buttons and actions).


## Mirror Pose 1.1.0: Blend to Mirror

- **Blend to Mirror** moves the pose part of the way to its mirror image:
  0% is the pose as it is, 100% is what Mirror Pose gives. Open it from the
  new fold-out button on Mirror Pose, or its right-click menu.
- **Drag** the bar: the pose follows live. Release to keep it as one undo
  step; Esc or right-click while dragging cancels. The bar then slides back
  to 0%, so the next drag starts from the new pose. **25 / 50 / 75 / 100%**
  buttons apply a set amount.
- **Selected Controls**: only the selected controls move, each toward the
  mirror of its partner. Select the right hand, drag, and it turns into the
  left hand's pose while the left hand stays as it is.
  **Whole Character**: both sides swap gradually.
- Rotations turn along the shortest arc, so a half blend never wobbles
  through odd angles. Translations and custom attributes (finger curls...)
  blend evenly; on / off and IK / FK switches flip at 50%.
- With auto-key on, animated channels are keyed when you release, like
  Mirror Pose. Dragging itself sets no keys and fills no undo queue.

## Fixes

- **Maya crash on quit**: when Maya closed, it could crash in PySide6 or
  shiboken6 and write a MayaCrashLog. The toolbar now deletes everything it
  made in Qt (the toolbar itself, its windows, popups and event filters)
  before Python shuts down.
- **Mirror Pose undo**: run from the toolbar, the first Ctrl+Z after Mirror
  Pose could do nothing (switching auto-key back on left an extra undo
  step). One Ctrl+Z now undoes the mirror.

## Fixes in 1.1.38

- **Arc Tracer**: the window's close button (the X in its title bar) now
  works. In Maya 2027 it did nothing, so the window could not be closed.
- **What's New**: the same fix for the toolbar's What's New window.

### New in 1.1.37

Three new actions in Temp Controls, which completes the toolbar expansion
plan's phase 2. Tangent Tools, the Inbetweener and Arc Tracer get
redesigned windows: Tangent Tools adds Break and Unify, and Arc Tracer adds
a trail list to show, hide or delete single trails.

## Temp Controls 1.1.0: Object space, Grab and Release

- **Object space**: each temp control uses its rig control's own axes, fixed
  at the current frame. Slide a hand along its own forward axis over the
  whole shot, or move a COG along a slope. Click the arrow in the Temp
  Controls button's corner -> **Object Space**.
- **Grab**: select temp controls (or their rig controls), then last the
  object to grab, and click **Grab**. From the current frame on they move
  with that object: a hand picking up a cup, a foot planted on a moving
  platform.
- **Release**: select them and click **Release**. From the current frame on
  they are back in their own space (world, the group control, or the relative
  carrier): the hand puts the cup down.
- Grab and release **keep the motion as it is**: nothing moves when you
  click, only later edits follow the new space. To make a grabbed control
  stick to the object instead, choose **Grab: Hold pose** in the Temp
  Controls window (right-click the button -> Open Temp Controls).
- A grab or release replaces any later grab or release of the same control,
  so work from the start of the shot to the end.
- Each grab or release is one undo step. Bake Down and Cancel work as before
  and remove the space setup with the temp controls.

- **Help**: the Temp Controls window has a **Help** menu with a guide,
  including step-by-step Grab and Release with pictures. It is also on the
  button's right-click menu (**Help: How to Grab and Release**).

## Tangent Tools 1.2.0: new window, Break and Unify

- The Tangent Tools window is redesigned: compact sections for Tangent
  Type, Shaped, Handles, Infinity and Graph Editor, each button with a
  small picture of what it does, descriptions in the tooltips, and a status
  line that says how many keys the last click changed.
- **Bounce** (both sides, In, Out), **Flow** and **Cycle Match** (both
  directions) are now in the window too, not only on the toolbar.
- **Break**, **Unify** and **Unify to Default** tangents, for one key or
  many: the highlighted Time Slider range, else the keys selected in the
  Graph Editor, else the key on the current frame. Unify links the handles
  again and keeps each where you set it; Unify to Default also puts the key
  back to Maya's default tangent type, so the handles are worked out
  afresh. All three are on the Tangent Tools button's right-click menu too.
- The window opens fully on screen.

## Inbetweener: compact window

- The Inbetweener window is redesigned to fit on screen with Blending Tools
  open (about half its old height): flat sections with a coloured edge per
  slider, descriptions moved to tooltips, Overshoot and Scan Default Pose in
  their section headers, and the window keeps itself on screen when it
  grows. The sliders work as before.

## Arc Tracer: trail list

- The Arc Tracer window is redesigned to match the other tools and gets a
  trail list, like Maya's Motion Trail Editor. Each trail is listed with its
  colours; tick or untick a trail to show or hide just that one. Pick trails
  and click Delete Selected, or use Delete All, Show All, Hide All and Select
  Objects. Double-click a trail to select its object.
- Create, Range and Style keep every earlier option. The toolbar shortcuts
  fold away under their own heading.
- Hidden trails are not updated while hidden, so the scene stays fast.

## Fixes in 1.1.37

- **Temp Controls, Grab and Release with Keep motion**: grabbing an object
  that moves no longer makes the hand drift between keys. The temp control
  is checked on every frame and keys are added only where they are needed.
- **Temp Controls, Create**: a temp control now follows its rig control on
  every frame, also where a parent group moves the control between its own
  keys (common on IK hand controls) and on mirrored right-side controls.
  Before, the control could be pulled off its pose between keys.
- **Reset Tool, All**: the viewport now shows the reset pose straight away
  on animated controls, without moving the Time Slider.

## Toolbar

- New badges on the Temp Controls buttons for Object Space, Grab and Release.
