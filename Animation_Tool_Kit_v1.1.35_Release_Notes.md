# Animation Tool Kit 1.1.35 — Arc Tracer

New tool: **Arc Tracer** 1.0.0, on the toolbar in the viewport group. Toolbar
tools can now **expand and collapse** their own action buttons.

## New: Arc Tracer motion trails

Select objects and click **Arc Tracer** to draw a trail of where each one is
on every frame, so arcs, spacing and easing can be read straight in the
viewport:

- keys are drawn as larger squares, the current frame as a white dot
- the past and the future take different colours, and each new trail gets
  its own pair of colours
- the trail updates as you change keys, drag controls or undo
- trails draw on top of the geometry and are never saved with the scene;
  creating and removing them adds nothing to the undo queue

Hold a modifier key when you click for the other actions:

- **Shift+Click**: create a trail and keep the existing ones
- **Ctrl+Click**: remove the selected objects' trails (all trails with
  nothing selected)
- **Ctrl+Shift+Click**: trail in **camera space**, the arcs as the shot
  camera sees them, even when the camera moves
- **Alt+Click**: **offset** the trail: drag it beside the character to
  compare arcs; Alt+Click again to snap it back
- **Alt+Shift+Click**: **orientation tracking**: a small tracker is added
  to the object; move it to a nose tip or fingertip and the trail follows
  that point, so rotations draw arcs too
- **Ctrl+Alt+Click**: **set the range**: the highlighted Time Slider range,
  or pick the playback range or a number of frames around the current frame
  (that trail follows the time as you scrub)
- **Ctrl+Alt+Shift+Click**: cycle the **style**: line and dots, dots only
  (with frame numbers on keys), line only, fading

**Hide / Show** (the eye button among the expanded Arc Tracer buttons, and
the right-click menu) hides every trail without removing it, and shows them
again. Hidden trails keep their settings and stop updating until shown;
creating a new trail shows them again.

Right-click the button for every action and the **Options** window (range,
sample step, line width, dot size, draw on top, frame numbers, tracker axis
and a list of the shortcuts).

## New: expand and collapse tool buttons

Tools with several actions show a small arrow in the corner of their
button. Click the arrow to show the actions as their own buttons beside the
tool, and again to fold them away. Right-click a tool for **Expand / Collapse
... Buttons** too. The choice is remembered.

- **Arc Tracer**: hide / show, remove, create, camera space, offset,
  orientation tracking, style and range (collapsed on a new install: click
  the arrow on its button to show them)
- **Tangent Tools**: Auto Spline, Linear and Stepped (expanded, as before)
- **Reset Tool**: reset translate, rotate or scale
- **Mirror Pose**: mirror the selected controls only

Expanded buttons also appear in group and More pop-outs.

## Fixes

- The installer finishes on a busy Maya too: in some sessions (seen in
  Maya 2027.1) the toolbar did not open and the Installation complete window
  never appeared after the drag and drop.
- Arc Tracer trails draw in Maya 2027: the trail node read its points as an
  empty list, so nothing showed.
- After an undo, Arc Tracer updates the trails once (not twice) and redraws
  the viewport straight away.

## Installation complete window

After installing, a new window shows the version, the release date and these
release notes, with links to the GitHub release notes and
[shepstone.ca/software](https://shepstone.ca/software). Right-click the gear
button and choose **What's New** to open it again.

## Retained features

Includes everything from 1.1.34: Mirror Pose, and all earlier tools and
fixes.
