# Animation Tool Kit 1.1.38 — close button fix

A fix for 1.1.37. Everything new in 1.1.37 is listed below it.

## Fixes

- **Arc Tracer**: the window's close button (the X in its title bar) now
  works. In Maya 2027 it did nothing, so the window could not be closed.
- **What's New**: the same fix for the toolbar's What's New window.

**New in 1.1.37:** Three new actions in Temp Controls, which completes the toolbar expansion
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
