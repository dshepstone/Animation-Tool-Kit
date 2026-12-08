# Animation Tool Kit 1.1.37 — Micro Move / Rotate, Temp Controls grab and release

One new tool and three new actions in Temp Controls. This completes the
toolbar expansion plan's phase 2.

## New: Micro Move / Micro Rotate

Maya's own Move and Rotate manipulators, slowed down for precise posing.
Click the button for **Micro Move**. Click the arrow in its corner to show
two buttons beside it: **Micro Move** (T) and **Micro Rotate** (R). The normal manipulator appears and works as usual: axis
handles, plane handles, and the world / object / gimbal modes set in Maya's
Move and Rotate tools. The selection just travels a percentage of what you
drag: at 10 %, dragging a handle 10 cm moves the control 1 cm, and turning
the rotate ring 45 degrees turns it 4.5 degrees.

- **Speed**: right-click the button -> 1, 5, 10 (default), 25 or 50 %, or
  **Set Speed...** for any percentage. It is remembered between sessions.
- Click the button again, press W / E / R, or pick another tool to go back
  to normal speed.
- Each drag is one undo step, and Auto Key keys the slowed values.
- Right-click -> **Debug Log On / Off** prints every drag step to the
  Script Editor, in case a drag isn't slowed.
- Locked channels are left alone.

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

- Micro Move / Rotate sits next to Micro Manipulator in the viewport group.
- New badges on the Temp Controls buttons for Object Space, Grab and Release.
