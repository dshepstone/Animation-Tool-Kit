# Animation Tool Kit 1.1.40 — Workspace window and Temp Pivot

Set the toolbar up the way you work and keep it as a named workspace:
where it docks, how it is arranged and what it shows. The Full layout now
uses two rows, and the bar grows or shrinks to fit. Temp Pivot is rebuilt:
turn the selection around any point, with nothing left in the scene.

## Workspace window

- **Open it** from the gear menu -> **Workspace...**, from ATK Search
  (type `workspace`), or from Settings -> **Open the Workspace Window...**.
  Every change shows on the bar straight away and is kept in the active
  workspace.
- **Workspaces**: **Full** (every tool, two rows), **Compact** (grouped, one
  row) and **Minimal** (your most used tools), plus your own. **New**,
  **Rename**, **Delete**, **Import** and **Export** (`.atkworkspace` files to
  share a set-up). A changed built-in shows a `*`; **Restore Defaults** puts
  it back. Switch workspaces from the gear menu's **Workspaces** list too.
- **Placement**: above or below the Time Slider, the shelf, the status line
  or the viewport, at the left or right of Maya's window, or floating.
  Docking the bar somewhere and then choosing its first place again puts it
  back exactly where it was.
- **Arrangement**: align left, centre or right; one, two or three rows;
  small, medium or large icons; the bar style (Full, Grouped, Most Used,
  Custom), Expert mode and how many tools Most Used shows.
- **Contents**: tick which groups, tools and fold-out buttons show, and which
  tools are opened out or their buttons pinned. **Show Everything** puts
  every group, tool and button back on the bar.

## Toolbar

- **Full on two rows**: the Full layout splits into two rows at a group
  boundary, keeping the group order, pins and fold-outs. An old one-row Full
  layout moves to two rows once.
- **The bar fits its rows**: changing the rows or icon size grows or shrinks
  the docked bar at once, without Reload Scripts. A bar too long for one row
  at its icon size adds rows by itself, so buttons never overlap; the
  Workspace window says when it does.

## Temp Pivot 1.1.0

- **Click Temp Pivot**: a temporary pivot handle appears at the last selected
  object's pivot, with pivot editing on. Drag the pivot where you want it,
  press **D**, then move or rotate: every selected object follows, keeping
  its offset. No constraint, and no object's own pivot changes.
- The handle stays live until you click the button again, which keeps the
  result and selects the objects again. Changing frame writes the pose so
  far and carries on; deleting the handle cancels. The whole turn is one
  undo step.
- New fold-out buttons and right-click actions: **Reactivate Last Temp
  Pivot**, **Temp Pivot at Centre**, **Temp Pivot World Axes**, **Temp Pivot
  on Last Selected** (the others turn around it, like a hand around a held
  prop), **Edit Pivot On / Off**, **Reset Pivot** and **Finish**.
- The keyed **Pivot Rig** window, for pivots animated over many frames, is
  still there on the right-click menu and a fold-out button.
- Temp Pivot starts collapsed on the bar; open it out to see its buttons.

## Install

Drag `install_atk_toolbar.mel` into Maya's viewport. Your toolbar layout,
icon size and dock position carry over, kept in the **Full** workspace (shown
as **Full \***) until you pick another.
