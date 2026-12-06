# Animation Tool Kit 1.1.36 — Temp Controls, Key Edit, new tangents and a tidier toolbar

Three new tools, new actions in four existing tools, and a quicker way to choose
what the toolbar shows: every tool now starts collapsed (the basic tangents
stay on the bar), and any action button can be pinned to stay on the bar.

## New: Temp Controls

Animate a rig control in a different space for a while, then bake it back.
Select rig controls and click the button: each one gets a temp control (an
orb) that follows its animation, and the rig control is constrained to it.
Move and key the temp control; when done, **Bake Down** keys the rig
controls and removes the setup.

- **World space** (the button's click): animate an FK hand or foot in world
  space, or rework a COG path.
- **Relative**: select the controls, then (last) the object that carries
  them: a hand holding a prop, a character on a vehicle.
- **Group**: one square control at the centre carries all the selected
  controls: move, turn or scale them together.
- **Bake Down**: keys the rig controls over the range (on the rig's key
  times, or every frame; keys outside the range are kept). With only temp
  controls selected, the button's click bakes them down.
- **Cancel**: removes the setup and puts the original animation back.

The range is the highlighted Time Slider range, else the playback range.
Locked channels are left alone. Nothing in the rig is changed: the setup lives
in `atkTempControls_grp`, and every action is one undo step. Right-click the
button -> **Open Temp Controls** for the options window (keys on rig keys or every frame, range, size).

## New: Key Edit

One button for everyday key editing. Click it to **copy keys**; its action
buttons (click the arrow in its corner) **cut**, **paste**, **paste relative**, **delete** and
**clear animation**. Each one works on:

1. the range highlighted (Shift-drag) on the Time Slider, else
2. the keys selected in the Graph Editor or Dope Sheet, else
3. the key on the current frame of the selected objects.

Channels highlighted in the Channel Box narrow it to those channels.

- **Paste** lands on the current frame (or the start of the highlighted range)
  and replaces the keys in the span it covers.
- **Paste Relative** also shifts each pasted curve so it starts from the
  current pose: add a copied motion on top of a different pose.
- **Clear Animation** removes every key of the selection.

Every action is one undo step.

## New: Tumble Around Selection

Click once and the camera tumbles around whatever is selected, with no need to
press F first; click again to go back to how Maya tumbled before. Uses Maya's
own tumble settings and is remembered between sessions.

## Tangent Tools: Bounce, Flow and Cycle Match

- **Bounce**: sharp tangents with no ease, for contacts that hit hard.
  Right-click the Tangent Tools button for **In only** (shark fin) or **Out
  only**.
- **Flow**: each key's tangent follows the keys either side, so motion carries
  through instead of settling (small overshoots allowed). Good for tails, hair
  and follow-through.
- **Cycle Match**: the last key takes the first key's tangent so a cycle loops
  without a hitch. Shift+click, or select the first key, to match the first
  key to the last instead.

## Inbetweener: Pull / Push

A new **PP** slider in the Inbetweener window and the toolbar slider. It
softens (pull) or strengthens (push) the motion: the selected keys move toward
or away from the straight line joining the keys either side. Fully left makes
the keys linear; fully right doubles their distance from the line.

## Reset Tool: All Channels and Whole Character

The Reset Tool's button now starts collapsed; the arrow in its corner shows
Translate, Rotate, Scale and two new actions:

- **Reset All Channels**: every keyable channel of the selection, custom
  attributes too, back to its rest value.
- **Reset Whole Character**: select any control and every control of that
  character goes back to its rest pose: custom channels too (foot roll,
  bank, twist, switches), and every control in the rig's control set, even
  ones that are not curves or sit outside the rig's namespace.

Rest values come from Character Snapshot when the rig has one, else from
Maya's attribute defaults. Animated channels are keyed at the current frame
so the reset holds when the frame changes, whether or not Auto Key is on.
Channels driven by a constraint or connection are left alone and listed in
the Script Editor.

**Character Snapshot** 1.5.0 also takes in every member of the rig's control
sets, so controls that are not NURBS curves are captured with their rest
values.

## Toolbar: choose what it shows

- Every tool with action buttons now **starts collapsed** (a one-time reset
  of the expand state when updating). Click the small arrow in a tool's
  corner to show its buttons. The basic tangents (Auto Spline, Linear,
  Stepped) come pinned, so they stay on the bar; Bounce, Flow and Cycle Match
  fold away with the rest of Tangent Tools.
- **Pin** any action button to keep it on the bar while its tool is
  collapsed: right-click the button -> **Pin "..." to Toolbar**, or right-click
  the tool -> **Pinned Buttons**. Pinned buttons carry a small white pin. For
  example, pin Reset Translate and keep the rest of the Reset Tool folded.
- Right-click any tool: **Hide ... From Toolbar**.
- Right-click an action button: **Hide "..." Button**; the **Buttons** menu
  ticks each of the tool's action buttons on or off.
- Right-click the settings button: **Tools** lists every tool, grouped, with a
  tick to show or hide it, plus **Tool Buttons** and **Show All Tools and
  Buttons**.
