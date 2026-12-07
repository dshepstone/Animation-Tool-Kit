# Animation Tool Kit 1.1.37 — Micro Mode, Temp Controls grab and release

One new tool and three new actions in Temp Controls. This completes the
toolbar expansion plan's phase 2.

## New: Micro Mode

Precise dragging without opening a window. Click the button and the viewport
becomes a slow drag tool; click it again (or pick any other tool) to go back
to the tool you were using.

- **Drag** anywhere in the viewport: the selection moves in the camera's view
  plane at a fraction of the mouse speed.
- **Channels highlighted in the Channel Box**: a left / right drag changes
  just those channels, custom attributes too (foot roll, finger curls...).
- **Shift + drag**: one direction only (the first one you drag).
- **Ctrl + drag**: turn the selection around the camera's view axis.
- **Speed**: right-click the button -> 1, 5, 10 (default), 25 or 50 %.
  Remembered between sessions.

Each drag is one undo step, and Auto Key keys the animated channels you drag.
The Micro Manipulator window is still there for slider-based nudging.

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

## Toolbar

- Micro Mode sits next to Micro Manipulator in the viewport group.
- New badges on the Temp Controls buttons for Object Space, Grab and Release.
