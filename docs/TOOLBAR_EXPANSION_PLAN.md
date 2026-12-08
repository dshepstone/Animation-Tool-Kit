# ATK toolbar expansion plan (1.1.36 onward)

Ten requests, built in order of effort. Every tool is an original ATK
design: our own names, icons and UI, nothing copied from other toolkits.

## Phase 1: quick wins (ZIP for testing: 1.1.36)

| # | Request | ATK design | Where |
|---|---|---|---|
| A | Add / remove tools like other bars | Right-click any tool: **Hide This Tool**. Right-click the ATK settings button: **Tools** menu with a tick per tool, grouped, plus **Show All Tools**. Right-click an expandable tool: **Buttons** menu with a tick per action button, so each one can be hidden. | `atk_toolbar.py`, `atk_layout.py` (`hidden_variants`) |
| B | Copy / cut / paste / delete keys, clear animation | New **Key Edit** tool. One button (Copy) plus action buttons: Cut, Paste, Paste Relative, Delete, Clear Animation. Each works on the keys selected in the Graph Editor, else the highlighted Time Slider range, else the current frame of the selected objects. Paste replaces keys in the pasted span; Paste Relative offsets the pasted keys to start from the current values. | new `Key_Edit_1_0_0/key_edit.py` |
| C | Tumble around selection | New **Tumble Around Selection** toggle (button lit while on). Turns on Maya's tumble "auto-set pivot" for every tumble tool and restores the old setting when switched off. Remembered between sessions. | new `Tumble_Selection_1_0_0/tumble_selection.py` |
| D | Expand the Reset tool | Reset Tool becomes expandable (collapsed by default): Translate, Rotate, Scale, **All Channels** (every keyable channel back to its default, custom attributes included) and **Whole Character** (every control of the selected rig). Defaults come from Character Snapshot's stored rest pose when there is one, else Maya's attribute defaults. | `transform_reset_tool.py` |
| E | Bounce tangent | Tangent Tools action: sharp, no-ease tangents for contacts. Click = both sides; right-click menu: In only (shark fin), Out only. | `tangent_tools/core.py` |
| F | Flow tangent | Tangent Tools action: each key's slope follows its neighbours (momentum kept, overshoot allowed). For tails, hair and follow-through. | `tangent_tools/core.py` |
| G | Cycle match tangent | Tangent Tools action: makes the last key's tangent match the first key's so a cycle loops without a hitch. Shift+click matches the first key to the last. | `tangent_tools/core.py` |
| H | Pull / push keys (amp / deamp) | New **PP** mode on the Inbetweener slider (window and toolbar slider). Scales the selected keys away from (push) or toward (pull) the straight line between the keys either side; fully left makes them linear. | `vertex_tweener.py` |

Phase 1 was tested as ZIPs built from the branch and released as 1.1.36.

After the first test (test1):

- Reset Whole Character keys animated channels so the reset holds with Auto
  Key off, and covers every member of the rig's control sets; Character
  Snapshot captures control-set members too.
- Every tool starts collapsed; any action button can be pinned to stay on
  the bar (small white pin on its icon).

## Phase 2: larger tools (ZIP for testing: 1.1.37)

| # | Request | Notes |
|---|---|---|
| I | Micro control | **Tried in the 1.1.37 test builds, then taken out** as not working well enough. test1 had a drag-in-the-viewport tool; test2-test4 had Micro Move / Micro Rotate, copies of Maya's Move and Rotate tool contexts that scaled each manipulator step to a speed (% of normal). The code is in git history (commit 97d06b7, `Micro_Mode_1_0_0/micro_mode.py`). Findings from testing in Maya 2027: Maya's manipulators carry on from a value set mid-drag; on release Maya re-applies its own full-speed value, so the slowed value has to be put back (and re-keyed) in the post-drag hook; context hooks set from Python must be Python code. The Micro Manipulator window is still available. |
| J | Temp Controls | **v1 in 1.1.36:** world, relative (last selected carries them) and group spaces; bake down on the rig's key times or every frame; cancel restores the original curves; one undo step each. **1.1.37 (Temp Controls 1.1.0):** Object space (the control's own axes at the current frame); Grab / Release from the current frame (keep motion, or hold pose); one undo step each. `Temp_Controls_1_0_0/temp_controls.py`, checked by `tests/check_temp_controls_maya.py` and `tests/check_phase2_maya.py`. |

## Not in scope

Master Spline, curve sliders beyond Pull / Push, Space Switcher: see the
animBot comparison notes in the conversation.
