"""Mirror Pose - flip a character's whole pose in one click.

Part of the Animation Tool Kit (ATK). Left and right controls swap their
poses, and centre controls (spine, chest, pelvis, neck, head, COG...) are
flipped across the character's mirror plane, so a run or walk pose becomes
its true mirror image.

How it works
------------
For every control the tool needs the frame its channels act in at the
rig's rest pose. It briefly puts the character in its rest pose (undo and
auto-key are suspended), samples each control's parent space, joint orient,
rotate axis and rotate order, then puts the pose back exactly as it was.

With those rest frames the mirror is exact rather than a guess per channel:

    rotation:     F_dst = F0_dst . S . F0_src^-1 . F_src . S
    translation:  dt_dst = dt_src . P_src . S . P_dst^-1

(row-vector convention, as Maya uses; S is the reflection across the
character's mirror plane, F the frame the rotate channels act in, P the
parent space the translate channels act in, 0 = rest pose.) The same
formula handles behaviour-mirrored rigs, orientation-mirrored rigs, rotated
joint orients and centre controls, so no per-rig set-up is needed.

The mirror plane is fitted from the rest positions of the left / right
pairs, so it is right even when the rig is built facing along X. Controls
at the top of the hierarchy that place the whole character in the shot
(world / global / main ...) are left where they are; mirroring them would
move the character instead of mirroring the pose.

Pairing uses the Character Snapshot tool's data when a snapshot exists for
the rig (manual pairs, exclusions, rest pose), and otherwise matches common
left / right name tokens (lf/rt, l/r, left/right, L_/R_, armL ...).

Usage
-----
    import mirror_pose
    mirror_pose.mirror_pose()          # whole character of the selection
    mirror_pose.mirror_selected()      # only the selected controls (and
                                       # their partners)
    mirror_pose.show_blend()           # Blend to Mirror window
    mirror_pose.blend_to_mirror(50)    # half way to the mirror, selected
                                       # controls only

Blend to Mirror
---------------
Moves the pose part of the way to its mirror image: 0 % is the pose as it
is, 100 % is what Mirror Pose gives. Rotations turn along the shortest arc
(quaternion slerp), so a blend never wobbles through odd Euler angles;
translations and custom attributes blend linearly, and on / off or enum
switches flip at 50 %. With "selected controls" only the selected controls
move, each toward the mirror of its partner (one hand into the other's
pose); with "whole character" both sides swap gradually.

Anything that stops the mirror is explained in a pop-up; nothing fails
silently.

Version: 1.1.0
"""

import math
import re

try:
    import maya.cmds as cmds
except ImportError:                     # pure-math helpers stay importable
    cmds = None

__version__ = "1.1.0"

TOOL_TITLE = "Mirror Pose"

_TRANSLATE = ("translateX", "translateY", "translateZ")
_ROTATE = ("rotateX", "rotateY", "rotateZ")
_SCALE = ("scaleX", "scaleY", "scaleZ")
_TRS = _TRANSLATE + _ROTATE + _SCALE

# Maya rotateOrder enum -> order the axes are applied in (row vectors:
# xyz applies X first).
ROTATE_ORDERS = {0: (0, 1, 2), 1: (1, 2, 0), 2: (2, 0, 1),
                 3: (0, 2, 1), 4: (1, 0, 2), 5: (2, 1, 0)}

# Left / right naming conventions tried when no Character Snapshot exists.
SIDE_TOKEN_PAIRS = [
    ("lf", "rt"), ("lt", "rt"), ("lf", "rf"), ("l", "r"),
    ("left", "right"), ("lft", "rgt"),
]

# Name hints for controls that place the whole character in the shot.
PLACEMENT_HINTS = ("world", "global", "master", "placement", "main", "local",
                   "god", "root", "traj", "all")

# A control above at least this share of the character's other controls is
# treated as a placement control (if its name or position says so).
_PLACEMENT_COVERAGE = 0.8

# Snap the fitted mirror plane to a world axis when within this many degrees.
_AXIS_SNAP_DEG = 5.0


# ---------------------------------------------------------------------------
# 3x3 matrix helpers (lists of rows, row-vector convention)
# ---------------------------------------------------------------------------

def m3_identity():
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def m3_mul(*mats):
    out = mats[0]
    for b in mats[1:]:
        a = out
        out = [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
               for i in range(3)]
    return out


def m3_det(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def m3_inv(m):
    d = m3_det(m)
    if abs(d) < 1e-12:
        return None
    c = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            r = [x for x in range(3) if x != j]
            s = [x for x in range(3) if x != i]
            minor = m[r[0]][s[0]] * m[r[1]][s[1]] - m[r[0]][s[1]] * m[r[1]][s[0]]
            c[i][j] = ((-1) ** (i + j)) * minor / d
    return c


def m3_from_m4(m16):
    """Upper-left 3x3 of a flat 16-value Maya matrix."""
    return [list(m16[0:3]), list(m16[4:7]), list(m16[8:11])]


def m3_normalize_rows(m):
    out = []
    for row in m:
        length = math.sqrt(sum(v * v for v in row)) or 1.0
        out.append([v / length for v in row])
    return out


def vec_mul_m3(v, m):
    return [sum(v[i] * m[i][j] for i in range(3)) for j in range(3)]


def reflection(normal):
    """Reflection across the plane through the origin with this normal."""
    n = list(normal)
    length = math.sqrt(sum(v * v for v in n)) or 1.0
    n = [v / length for v in n]
    return [[(1.0 if i == j else 0.0) - 2.0 * n[i] * n[j] for j in range(3)]
            for i in range(3)]


def _axis_rot(axis, angle_rad):
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    if axis == 0:
        return [[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]]
    if axis == 1:
        return [[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]]
    return [[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]]


def euler_to_m3(angles_deg, rotate_order=0):
    """Maya Euler angles (degrees) for a rotateOrder -> 3x3 matrix."""
    m = m3_identity()
    for axis in ROTATE_ORDERS.get(rotate_order, (0, 1, 2)):
        m = m3_mul(m, _axis_rot(axis, math.radians(angles_deg[axis])))
    return m


def _closest_turn(value, hint):
    return value + 360.0 * round((hint - value) / 360.0)


def m3_to_euler(m, rotate_order=0, hint=None):
    """3x3 rotation -> Maya Euler angles (degrees) for a rotateOrder.

    Of the two equivalent solutions, and their 360 degree turns, the one
    closest to *hint* (the control's current values) is returned so
    animation curves don't jump.
    """
    i, j, k = ROTATE_ORDERS.get(rotate_order, (0, 1, 2))
    # Column-vector form of the same rotation: Rk . Rj . Ri.
    q = [[m[c][r] for c in range(3)] for r in range(3)]
    parity = 1.0 if (i, j, k) in ((0, 1, 2), (1, 2, 0), (2, 0, 1)) else -1.0
    cos_b = math.sqrt(q[k][j] ** 2 + q[k][k] ** 2)
    b = math.atan2(-parity * q[k][i], cos_b)
    if cos_b > 1e-9:
        a = math.atan2(parity * q[k][j], q[k][k])
        c = math.atan2(parity * q[j][i], q[i][i])
    else:                                       # gimbal lock
        c = 0.0
        a = math.atan2(-parity * q[j][k], q[j][j])
    ref = list(hint) if hint is not None else [0.0, 0.0, 0.0]
    best, best_dist = None, None
    for sa, sb, sc in ((a, b, c), (a + math.pi, math.pi - b, c + math.pi)):
        vals = [0.0, 0.0, 0.0]
        vals[i], vals[j], vals[k] = (math.degrees(sa), math.degrees(sb),
                                     math.degrees(sc))
        vals = [_closest_turn(v, h) for v, h in zip(vals, ref)]
        dist = sum(abs(v - h) for v, h in zip(vals, ref))
        if best is None or dist < best_dist - 1e-9:
            best, best_dist = vals, dist
    return best


# ---------------------------------------------------------------------------
# Quaternions (for Blend to Mirror)
# ---------------------------------------------------------------------------

def quat_from_m3(m):
    """Unit quaternion (w, x, y, z) of a 3x3 rotation matrix."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0.0:
        k = 2.0 * math.sqrt(tr + 1.0)
        q = (0.25 * k, (m[1][2] - m[2][1]) / k, (m[2][0] - m[0][2]) / k,
             (m[0][1] - m[1][0]) / k)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        k = 2.0 * math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2])
        q = ((m[1][2] - m[2][1]) / k, 0.25 * k, (m[1][0] + m[0][1]) / k,
             (m[2][0] + m[0][2]) / k)
    elif m[1][1] > m[2][2]:
        k = 2.0 * math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2])
        q = ((m[2][0] - m[0][2]) / k, (m[1][0] + m[0][1]) / k, 0.25 * k,
             (m[2][1] + m[1][2]) / k)
    else:
        k = 2.0 * math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1])
        q = ((m[0][1] - m[1][0]) / k, (m[2][0] + m[0][2]) / k,
             (m[2][1] + m[1][2]) / k, 0.25 * k)
    length = math.sqrt(sum(v * v for v in q)) or 1.0
    return tuple(v / length for v in q)


def m3_from_quat(q):
    """3x3 rotation matrix of a unit quaternion (inverse of quat_from_m3)."""
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)],
            [2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)],
            [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)]]


def quat_slerp(a, b, t):
    """Shortest-arc interpolation between unit quaternions a and b."""
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0.0:
        b, dot = tuple(-v for v in b), -dot
    if dot > 0.9995:
        out = [x + (y - x) * t for x, y in zip(a, b)]
    else:
        theta = math.acos(max(-1.0, min(1.0, dot)))
        sa = math.sin((1.0 - t) * theta) / math.sin(theta)
        sb = math.sin(t * theta) / math.sin(theta)
        out = [sa * x + sb * y for x, y in zip(a, b)]
    length = math.sqrt(sum(v * v for v in out)) or 1.0
    return tuple(v / length for v in out)


def blend_rotation(current, target, rotate_order, t):
    """Euler angles (degrees) part way (t = 0..1) from *current* to *target*.

    The two orientations are blended along the shortest arc; of the Euler
    solutions the one closest to the straight channel blend is returned, so
    curves stay continuous while dragging.
    """
    if t <= 0.0:
        return list(current)
    if t >= 1.0:
        return list(target)
    qa = quat_from_m3(euler_to_m3(current, rotate_order))
    qb = quat_from_m3(euler_to_m3(target, rotate_order))
    hint = [c + (g - c) * t for c, g in zip(current, target)]
    return m3_to_euler(m3_from_quat(quat_slerp(qa, qb, t)), rotate_order, hint)


def blend_value(old, new, t):
    """One non-rotation channel part way from *old* to *new*."""
    if t <= 0.0:
        return old
    if t >= 1.0:
        return new
    if isinstance(old, bool) or isinstance(old, int):
        return new if t >= 0.5 else old          # switches and enums
    return float(old) + (float(new) - float(old)) * t


# ---------------------------------------------------------------------------
# Mirror math
# ---------------------------------------------------------------------------

def rest_frame(sample):
    """Frame the rotate channels act in at rest: Ra . R(r0) . B."""
    return m3_mul(sample["ra"], euler_to_m3(sample["r0"], sample["ro"]),
                  sample["base"])


def mirror_rotation(src_rot, src, dst, S, hint=None):
    """Rotate values for *dst* that mirror *src* posed at *src_rot*.

    *src* / *dst* are rest samples: {"base": JO . parent rotation,
    "ra": rotate-axis matrix, "ro": rotateOrder, "r0": rest rotate}.
    For a centre control pass the same sample twice.
    """
    f_src = m3_mul(src["ra"], euler_to_m3(src_rot, src["ro"]), src["base"])
    f0_src_inv = m3_inv(rest_frame(src))
    base_dst_inv = m3_inv(dst["base"])
    ra_dst_inv = m3_inv(dst["ra"])
    if f0_src_inv is None or base_dst_inv is None or ra_dst_inv is None:
        return None
    r_dst = m3_mul(ra_dst_inv, rest_frame(dst), S, f0_src_inv, f_src, S,
                   base_dst_inv)
    return m3_to_euler(r_dst, dst["ro"], hint)


def mirror_translation(src_t, src, dst, S):
    """Translate values for *dst* that mirror *src* at *src_t*.

    The move away from the rest pose is taken into world space through the
    source's rest parent space, reflected, and brought back through the
    destination's.
    """
    p_dst_inv = m3_inv(dst["parent"])
    if p_dst_inv is None:
        return None
    delta = [src_t[i] - src["t0"][i] for i in range(3)]
    moved = vec_mul_m3(delta, m3_mul(src["parent"], S, p_dst_inv))
    return [dst["t0"][i] + moved[i] for i in range(3)]


def fit_mirror_normal(pair_positions):
    """Mirror-plane normal from rest positions of (left, right) pairs.

    Falls back to world X when there are no usable pairs, and snaps to the
    nearest world axis when the fitted normal is within a few degrees of it.
    """
    total = [0.0, 0.0, 0.0]
    for left, right in pair_positions:
        d = [left[i] - right[i] for i in range(3)]
        length = math.sqrt(sum(v * v for v in d))
        if length < 1e-6:
            continue
        if total != [0.0, 0.0, 0.0] and sum(d[i] * total[i] for i in range(3)) < 0:
            d = [-v for v in d]
        total = [total[i] + d[i] / length for i in range(3)]
    length = math.sqrt(sum(v * v for v in total))
    if length < 1e-6:
        return [1.0, 0.0, 0.0]
    n = [v / length for v in total]
    axis = max(range(3), key=lambda a: abs(n[a]))
    if abs(n[axis]) >= math.cos(math.radians(_AXIS_SNAP_DEG)):
        n = [0.0, 0.0, 0.0]
        n[axis] = 1.0
    return n


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def base_name(node):
    """Leaf name without DAG path or namespace."""
    return node.split("|")[-1].split(":")[-1]


def namespace_of(node):
    leaf = node.split("|")[-1]
    return leaf.rsplit(":", 1)[0] if ":" in leaf else ""


def _match_case(sample, word):
    if sample.isupper():
        return word.upper()
    if sample[0].isupper():
        return word.capitalize()
    return word.lower()


def _token_spans(name, token):
    """Spans where *token* is a whole side token in *name*.

    '_' / string edges match any case (lf_arm, arm_L, L_arm); camelCase
    edges match Title or UPPER case tokens of two or more letters
    (armLeft, handLF_ctrl) and upper-case single-letter suffixes (armL,
    handR_ctrl), so 'rt' inside 'shirt' never matches.
    """
    spans = []
    pat = r"(?:(?<=_)|(?<=\A))" + re.escape(token) + r"(?=_|\Z)"
    for m in re.finditer(pat, name, re.IGNORECASE):
        spans.append(m.span())
    if len(token) >= 2:
        for variant in {token.capitalize(), token.upper()}:
            pat = r"(?<=[a-z0-9])" + re.escape(variant) + r"(?=[A-Z0-9_]|\Z)"
            for m in re.finditer(pat, name):
                if m.span() not in spans:
                    spans.append(m.span())
    else:
        # Single-letter camelCase suffix: armL, handR_ctrl, legL1.
        pat = r"(?<=[a-z])" + re.escape(token.upper()) + r"(?=[0-9_]|\Z)"
        for m in re.finditer(pat, name):
            if m.span() not in spans:
                spans.append(m.span())
    return sorted(spans)


def side_of(name):
    """'left', 'right' or 'middle' from a control's base name."""
    for left, right in SIDE_TOKEN_PAIRS:
        has_l = bool(_token_spans(name, left))
        has_r = bool(_token_spans(name, right))
        if has_l != has_r:
            return "left" if has_l else "right"
    return "middle"


def partner_candidates(name):
    """Possible mirror names for *name*, best guess first."""
    out = []
    for left, right in SIDE_TOKEN_PAIRS:
        for tok, other in ((left, right), (right, left)):
            for start, end in _token_spans(name, tok):
                cand = name[:start] + _match_case(name[start:end], other) + name[end:]
                if cand != name and cand not in out:
                    out.append(cand)
    return out


def is_placement_name(name):
    """True for names such as world_ctrl, Main, global01_ctl or worldCtrl.

    Each '_' segment (digits ignored) is compared whole, or by its first
    camelCase word, so 'spine_pelvisMain_ctrl' is not a placement name.
    """
    for seg in name.split("_"):
        seg = re.sub(r"\d+", "", seg)
        if not seg:
            continue
        first = re.match(r"[A-Za-z][a-z]*", seg)
        words = {seg.lower(), first.group(0).lower() if first else ""}
        if words & set(PLACEMENT_HINTS):
            return True
    return False


# ---------------------------------------------------------------------------
# Failure report
# ---------------------------------------------------------------------------

def _show_report(title, problems, details="", icon="warning"):
    """Pop up why the mirror stopped (or what it skipped).

    The text also goes to the Script Editor, and a one-line warning to
    Maya's command line.
    """
    problems = [p for p in problems if p] or ["Unknown reason (see Script Editor)."]
    lines = ["{}: {}".format(TOOL_TITLE, title), ""]
    lines += ["  - {}".format(p) for p in problems]
    if details:
        lines += ["", details]
    print("\n" + "=" * 70 + "\n" + "\n".join(lines) + "\n" + "=" * 70)
    try:
        cmds.warning("{}: {} {}".format(TOOL_TITLE, title, problems[0]))
    except Exception:
        pass
    try:
        if cmds.about(batch=True):
            return
    except Exception:
        pass
    message = "\n\n".join(u"• {}".format(p) for p in problems)
    if details:
        message += "\n\n" + details
    try:
        cmds.confirmDialog(title="{} - {}".format(TOOL_TITLE, title),
                           message=message, button=["OK"], defaultButton="OK",
                           cancelButton="OK", dismissString="OK", icon=icon)
    except Exception:
        pass


def _in_view(message):
    try:
        cmds.inViewMessage(amg=message, pos="topCenter", fade=True,
                           fadeStayTime=1800)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Scene helpers
# ---------------------------------------------------------------------------

def _to_degrees():
    try:
        unit = cmds.currentUnit(query=True, angle=True) or "deg"
    except Exception:
        unit = "deg"
    return 180.0 / math.pi if unit.startswith("rad") else 1.0


def _curve_controls():
    """Every transform / joint that carries a NURBS curve shape."""
    out = []
    for shape in cmds.ls(type="nurbsCurve", long=True, noIntermediate=True) or []:
        for parent in cmds.listRelatives(shape, parent=True, fullPath=True) or []:
            if parent not in out:
                out.append(parent)
    return out


def _character_key(node):
    """Namespace, or the top DAG node for rigs without a namespace."""
    ns = namespace_of(node)
    if ns:
        return "ns:" + ns
    parts = [p for p in node.split("|") if p]
    return "root:" + (parts[0] if parts else node)


def _set_auto_key(state):
    """Switch auto-key without leaving a step in the undo queue (a stray
    step after the mirror would make the first Ctrl+Z do nothing)."""
    state = bool(state)
    if bool(cmds.autoKeyframe(query=True, state=True)) == state:
        return
    undo_on = cmds.undoInfo(query=True, state=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        cmds.autoKeyframe(state=state)
    finally:
        cmds.undoInfo(stateWithoutFlush=undo_on)


def _settable(plug):
    try:
        if not cmds.objExists(plug) or cmds.getAttr(plug, lock=True):
            return False
        inputs = cmds.listConnections(plug, source=True, destination=False,
                                      skipConversionNodes=True) or []
        return all(cmds.nodeType(n).startswith("animCurve") for n in inputs)
    except Exception:
        return False


def _numeric_attrs(ctrl):
    """Keyable scalar attributes (float / int / bool / enum)."""
    out = []
    for attr in cmds.listAttr(ctrl, keyable=True, scalar=True) or []:
        if attr == "visibility":
            continue
        try:
            if isinstance(cmds.getAttr("{}.{}".format(ctrl, attr)),
                          (int, float, bool)):
                out.append(attr)
        except Exception:
            continue
    return out


def _attr_default(ctrl, attr):
    if attr.startswith("scale"):
        fallback = 1.0
    else:
        fallback = 0.0
    try:
        values = cmds.attributeQuery(attr, node=ctrl, listDefault=True)
        if values:
            return float(values[0])
    except Exception:
        pass
    return fallback


def _load_snapshot(ctrl):
    """Character Snapshot for this control's rig, or None."""
    try:
        import character_snapshot_v1_0_0 as cs
    except Exception:
        return None
    try:
        prefix = cs.find_prefix_for_control(ctrl)
        return cs.load_snapshot(prefix) if prefix else None
    except Exception:
        return None


def _snapshot_defaults(snap, ctrl):
    if snap is None:
        return {}
    try:
        data = snap._control_data(ctrl) or {}
    except Exception:
        return {}
    return data.get("default_values") or {}


def _sample(ctrl, to_deg):
    """Rest-pose sample of the spaces a control's channels act in."""
    parents = cmds.listRelatives(ctrl, parent=True, fullPath=True) or []
    if parents:
        parent = m3_from_m4(cmds.xform(parents[0], query=True, worldSpace=True,
                                       matrix=True))
    else:
        parent = m3_identity()
    try:
        if cmds.attributeQuery("offsetParentMatrix", node=ctrl, exists=True):
            opm = cmds.getAttr("{}.offsetParentMatrix".format(ctrl))
            parent = m3_mul(m3_from_m4(opm), parent)
    except Exception:
        pass
    base = m3_normalize_rows(parent)
    ra = m3_identity()
    if cmds.nodeType(ctrl) == "joint":
        jo = cmds.getAttr("{}.jointOrient".format(ctrl))[0]
        base = m3_mul(euler_to_m3([v * to_deg for v in jo], 0), base)
    try:
        rax = cmds.getAttr("{}.rotateAxis".format(ctrl))[0]
        ra = euler_to_m3([v * to_deg for v in rax], 0)
    except Exception:
        pass
    return {
        "parent": parent,
        "base": base,
        "ra": ra,
        "ro": int(cmds.getAttr("{}.rotateOrder".format(ctrl)) or 0),
        "t0": [float(cmds.getAttr("{}.{}".format(ctrl, a))) for a in _TRANSLATE],
        "r0": [float(cmds.getAttr("{}.{}".format(ctrl, a))) * to_deg
               for a in _ROTATE],
        "pos": cmds.xform(ctrl, query=True, worldSpace=True, rotatePivot=True),
    }


# ---------------------------------------------------------------------------
# Character analysis
# ---------------------------------------------------------------------------

class _Character(object):
    """One character's controls, pairs, centres and placement controls."""

    def __init__(self, controls, snapshot):
        self.controls = list(controls)
        self.snapshot = snapshot
        self.by_leaf = {c.split("|")[-1]: c for c in self.controls}
        self.by_base = {}
        for c in self.controls:
            self.by_base.setdefault(base_name(c), c)
        self.partner = {}
        self.centres = []
        self.unmatched = []
        self.excluded = []
        self.placement = self._find_placement()
        self._pair_up()

    def _excluded(self, ctrl):
        try:
            return bool(self.snapshot and self.snapshot.is_excluded(ctrl))
        except Exception:
            return False

    def _find_partner(self, ctrl):
        if self.snapshot is not None:
            try:
                found = self.snapshot.find_partner_in_scene(ctrl)
            except Exception:
                found = None
            if found:
                hit = (self.by_leaf.get(found.split("|")[-1])
                       or self.by_base.get(base_name(found)))
                if hit and hit != ctrl:
                    return hit
        ns = namespace_of(ctrl)
        for cand in partner_candidates(base_name(ctrl)):
            hit = (self.by_leaf.get((ns + ":" if ns else "") + cand)
                   or self.by_base.get(cand))
            if hit and hit != ctrl:
                return hit
        return None

    def _find_placement(self):
        """Top-of-hierarchy controls that place the character in the shot."""
        others = len(self.controls) - 1
        out = []
        if others <= 0:
            return out
        for ctrl in self.controls:
            prefix = ctrl + "|"
            below = sum(1 for c in self.controls if c.startswith(prefix))
            if below < _PLACEMENT_COVERAGE * others:
                continue
            above = any(ctrl.startswith(c + "|") for c in self.controls)
            if not above or is_placement_name(base_name(ctrl)):
                out.append(ctrl)
        return out

    def _pair_up(self):
        for ctrl in self.controls:
            if ctrl in self.placement:
                continue
            if self._excluded(ctrl):
                self.excluded.append(ctrl)
                continue
            if ctrl in self.partner:
                continue
            partner = self._find_partner(ctrl)
            if partner and partner not in self.partner \
                    and partner not in self.placement \
                    and not self._excluded(partner):
                self.partner[ctrl] = partner
                self.partner[partner] = ctrl
            else:
                # Centre controls, and one-sided parts with no partner (a
                # hair strand only on the right), flip in place.
                self.centres.append(ctrl)
                if side_of(base_name(ctrl)) != "middle":
                    self.unmatched.append(ctrl)

    def left_right_pairs(self):
        done, out = set(), []
        for a, b in self.partner.items():
            if a in done:
                continue
            done.update((a, b))
            if side_of(base_name(a)) == "right" or side_of(base_name(b)) == "left":
                a, b = b, a
            out.append((a, b))
        return out


# ---------------------------------------------------------------------------
# Main entry points
# ---------------------------------------------------------------------------

def mirror_pose():
    """Mirror the whole pose of every character with a selected control."""
    return _run(selected_only=False)


def mirror_selected():
    """Mirror only the selected controls (pairs swap, centres flip)."""
    return _run(selected_only=True)


def show():
    """Toolbar launch: mirror the whole pose."""
    return mirror_pose()


def _gather_characters(selection):
    """{character key: [controls]} for the characters in the selection."""
    all_ctrls = _curve_controls()
    keys = []
    for node in selection:
        key = _character_key(node)
        if key not in keys:
            keys.append(key)
    out = {}
    for key in keys:
        ctrls = [c for c in all_ctrls if _character_key(c) == key]
        if ctrls:
            out[key] = ctrls
    return out


def _run(selected_only):
    try:
        return _mirror(selected_only)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        reason = str(exc).strip() or exc.__class__.__name__
        _show_report("Could not mirror the pose",
                     ["Maya raised an error: {}".format(reason)],
                     "The pose was put back as it was. The full error is in "
                     "the Script Editor.")
        return None


def _mirror(selected_only):
    selection = cmds.ls(selection=True, long=True, type="transform") or []
    if not selection:
        _show_report("Nothing selected", [
            "Select any control on the character you want to mirror, then "
            "click Mirror Pose again.",
        ], icon="information")
        return None

    characters = _gather_characters(selection)
    if not characters:
        _show_report("No rig controls found", [
            "The selection is not part of a rig with curve controls. Select "
            "a control (a NURBS curve) on the character.",
        ])
        return None

    to_deg = _to_degrees()
    sel_set = set(selection)
    summary, problems = [], []

    for key, controls in characters.items():
        snap = _load_snapshot(controls[0])
        char = _Character(controls, snap)
        if selected_only:
            targets = set()
            for c in controls:
                if c in sel_set:
                    targets.add(c)
                    if c in char.partner:
                        targets.add(char.partner[c])
        else:
            targets = set(char.partner) | set(char.centres)
        targets &= set(char.partner) | set(char.centres)
        if not targets:
            continue

        result = _mirror_character(char, targets, to_deg)
        name = key.split(":", 1)[1]
        if result["written"]:
            summary.append("{}: {} control{} mirrored".format(
                name, result["written"], "" if result["written"] == 1 else "s"))
        if not char.partner:
            problems.append(
                "{}: no left / right pairs were found, so only centre controls "
                "were flipped. Check the side names (lf/rt, l/r, left/right) or "
                "add manual pairs in Character Snapshot.".format(name))
        # One-sided controls and locked / driven channels are normal on
        # production rigs: list them in the Script Editor, no pop-up.
        notes = []
        if char.unmatched:
            notes.append("{} one-sided control{} flipped in place (no "
                         "partner): {}".format(
                             len(char.unmatched),
                             "" if len(char.unmatched) == 1 else "s",
                             ", ".join(base_name(c) for c in char.unmatched)))
        if result["skipped"]:
            notes.append("{} locked or driven channel{} left as they were: "
                         "{}".format(len(result["skipped"]),
                                     "" if len(result["skipped"]) == 1 else "s",
                                     ", ".join(result["skipped"])))
        for note in notes:
            print("[{}] {}: {}".format(TOOL_TITLE, name, note))
        if result["failed"]:
            problems.append("{}: could not solve the mirror for {}".format(
                name, ", ".join(base_name(c) for c in result["failed"][:6])))
        print("[{}] {}: pairs from {}, plane normal {}, {} pairs, {} centres, "
              "kept in place: {}".format(
                          TOOL_TITLE, name,
                          "Character Snapshot + names" if snap else "names",
                          [round(v, 3) for v in result["normal"]],
                          len(char.left_right_pairs()), len(char.centres),
                          ", ".join(base_name(c) for c in char.placement)
                          or "none"))

    if not summary and problems:
        _show_report("Could not mirror the pose", problems)
        return None
    if not summary:
        _show_report("Nothing to mirror", [
            "None of the selected controls has a mirror partner or is a centre "
            "control." if selected_only else
            "No mirrorable controls were found on the selected character.",
        ])
        return None

    _in_view("<hl>Mirror Pose</hl>  " + "; ".join(summary))
    if problems:
        _show_report("Mirrored with warnings", problems,
                     "Undo (Ctrl+Z) puts the original pose back.")
    return summary


def _mirror_character(char, targets, to_deg):
    """Sample the rest pose, solve and write the mirrored pose.

    Auto-key is put back to the user's setting whatever happens.
    """
    auto_key = cmds.autoKeyframe(query=True, state=True)
    try:
        return _mirror_character_inner(char, targets, to_deg, auto_key)
    finally:
        _set_auto_key(auto_key)


def _mirror_character_inner(char, targets, to_deg, auto_key):
    solved = _solve_mirror(char, targets, to_deg)
    skipped = _write_values(solved["plan"], solved["current"], auto_key,
                            "Mirror Pose")
    return {"written": len(solved["plan"]), "skipped": skipped,
            "failed": solved["failed"], "normal": solved["normal"]}


def _solve_mirror(char, targets, to_deg):
    """Mirrored values of every target, without changing the scene.

    Returns {"current", "plan", "failed", "normal", "samples",
    "rotate_now"}: *plan* maps each target to {attr: mirrored value}.
    Auto-key is switched off; the caller puts it back.
    """
    controls = char.controls
    # 1. Current pose of every control (and the values to restore).
    current = {}
    for ctrl in controls:
        values = {}
        for attr in _numeric_attrs(ctrl):
            try:
                values[attr] = cmds.getAttr("{}.{}".format(ctrl, attr))
            except Exception:
                continue
        current[ctrl] = values
    rotate_now = {c: [float(cmds.getAttr("{}.{}".format(c, a))) * to_deg
                      for a in _ROTATE] for c in controls}
    translate_now = {c: [float(cmds.getAttr("{}.{}".format(c, a)))
                         for a in _TRANSLATE] for c in controls}

    # 2. Rest pose: sample, then restore. Undo and auto-key are off so the
    #    round trip leaves no trace.
    undo_on = cmds.undoInfo(query=True, state=True)
    samples = {}
    changed = {}
    rest_values = {}
    _set_auto_key(False)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        for ctrl in controls:
            defaults = _snapshot_defaults(char.snapshot, ctrl)
            rest_values[ctrl] = rest = {}
            for attr in _TRS:
                if attr not in current[ctrl]:
                    continue
                value = defaults.get(attr)
                if value is None:
                    value = _attr_default(ctrl, attr)
                rest[attr] = float(value)
                plug = "{}.{}".format(ctrl, attr)
                if abs(float(current[ctrl][attr]) - rest[attr]) > 1e-9 \
                        and _settable(plug):
                    changed[plug] = current[ctrl][attr]
                    cmds.setAttr(plug, rest[attr])
        for ctrl in controls:
            try:
                smp = _sample(ctrl, to_deg)
            except Exception:
                continue
            # A locked channel that could not go to rest still counts as
            # being at rest, so its offset is mirrored like any other.
            rest = rest_values.get(ctrl, {})
            for i, attr in enumerate(_TRANSLATE):
                if attr in rest:
                    smp["t0"][i] = rest[attr]
            for i, attr in enumerate(_ROTATE):
                if attr in rest:
                    smp["r0"][i] = rest[attr] * to_deg
            samples[ctrl] = smp
    finally:
        for plug, value in changed.items():
            try:
                cmds.setAttr(plug, value)
            except Exception:
                pass
        cmds.undoInfo(stateWithoutFlush=undo_on)

    pair_pos = [(samples[a]["pos"], samples[b]["pos"])
                for a, b in char.left_right_pairs()
                if a in samples and b in samples]
    normal = fit_mirror_normal(pair_pos)
    S = reflection(normal)

    # 3. Solve every target from the captured pose.
    plan, failed = {}, []
    for dst in targets:
        src = char.partner.get(dst, dst)
        if src not in samples or dst not in samples:
            failed.append(dst)
            continue
        new = {}
        rot = mirror_rotation(rotate_now[src], samples[src], samples[dst], S,
                              hint=rotate_now[dst])
        trn = mirror_translation(translate_now[src], samples[src],
                                 samples[dst], S)
        if rot is None or trn is None:
            failed.append(dst)
            continue
        for i, attr in enumerate(_ROTATE):
            new[attr] = rot[i] / to_deg
        for i, attr in enumerate(_TRANSLATE):
            new[attr] = trn[i]
        if src != dst:
            # Scale and custom attributes (curls, IK/FK, foot roll ...) swap.
            for attr, value in current[src].items():
                if attr in _TRANSLATE or attr in _ROTATE:
                    continue
                if attr in current[dst]:
                    new[attr] = value
        plan[dst] = new

    return {"current": current, "plan": plan, "failed": failed,
            "normal": normal, "samples": samples, "rotate_now": rotate_now}


def _write_values(plan, current, auto_key, chunk_name):
    """Write {ctrl: {attr: value}} in one undo chunk, keying like auto-key
    would. Returns the channels that could not be set."""
    skipped, set_plugs = [], []
    cmds.undoInfo(openChunk=True, chunkName=chunk_name)
    try:
        _set_auto_key(False)
        for dst, values in plan.items():
            for attr, value in values.items():
                plug = "{}.{}".format(dst, attr)
                old = current[dst].get(attr)
                if old is not None and abs(float(old) - float(value)) < 1e-7:
                    continue
                if not _settable(plug):
                    if attr in current[dst]:
                        skipped.append("{}.{}".format(base_name(dst), attr))
                    continue
                try:
                    if isinstance(old, bool):
                        value = bool(round(value))
                    elif isinstance(old, int):
                        value = int(round(value))
                    cmds.setAttr(plug, value)
                    set_plugs.append(plug)
                except Exception:
                    skipped.append("{}.{}".format(base_name(dst), attr))
        if auto_key:
            for plug in set_plugs:
                try:
                    if cmds.keyframe(plug, query=True, keyframeCount=True):
                        cmds.setKeyframe(plug)
                except Exception:
                    pass
    finally:
        _set_auto_key(auto_key)
        cmds.undoInfo(closeChunk=True)
    return skipped


# ---------------------------------------------------------------------------
# Blend to Mirror
# ---------------------------------------------------------------------------

BLEND_TITLE = "Blend to Mirror"
OPT_BLEND_SCOPE = "atkMirrorBlendWhole"     # 1 = whole character


class MirrorBlend(object):
    """One blend: the mirror is solved once, then any amount can be shown
    (``preview``) or kept (``commit``, one undo step).

    With *selected_only* only the selected controls move, each toward the
    mirror of its partner; otherwise the whole character swaps gradually.
    """

    def __init__(self, selected_only=True):
        self.selected_only = selected_only
        self.channels = []      # (ctrl, kind, attrs, start, target, ro, to_deg)
        self.controls = 0
        self.message = ""
        self.amount = 0.0
        self._auto_key = None

    # -- set-up -----------------------------------------------------------
    def begin(self):
        """Solve the mirror. False (and self.message says why) if nothing
        can blend."""
        selection = cmds.ls(selection=True, long=True, type="transform") or []
        if not selection:
            self.message = "Select controls on the character first."
            return False
        characters = _gather_characters(selection)
        if not characters:
            self.message = "The selection is not part of a rig with curve controls."
            return False
        to_deg = _to_degrees()
        sel_set = set(selection)
        self._auto_key = cmds.autoKeyframe(query=True, state=True)
        try:
            for _key, controls in characters.items():
                char = _Character(controls, _load_snapshot(controls[0]))
                movable = set(char.partner) | set(char.centres)
                if self.selected_only:
                    targets = {c for c in controls if c in sel_set} & movable
                else:
                    targets = movable
                if not targets:
                    continue
                solved = _solve_mirror(char, targets, to_deg)
                self._add(solved, to_deg)
        finally:
            _set_auto_key(self._auto_key)
        if not self.channels:
            self.message = ("Nothing to blend: the selected controls already "
                            "match their mirror, or have no partner and are "
                            "not centre controls.")
            return False
        self.message = "{} control{}".format(
            self.controls, "" if self.controls == 1 else "s")
        return True

    def _add(self, solved, to_deg):
        current, samples = solved["current"], solved["samples"]
        for ctrl, values in solved["plan"].items():
            used = False
            rot_attrs = [a for a in _ROTATE
                         if a in values and _settable("{}.{}".format(ctrl, a))]
            if rot_attrs:
                start = [solved["rotate_now"][ctrl][i] for i in range(3)]
                target = [values[a] * to_deg if a in values else start[i]
                          for i, a in enumerate(_ROTATE)]
                if any(abs(s - g) > 1e-6 for s, g in zip(start, target)):
                    self.channels.append((ctrl, "rotate", rot_attrs, start, target,
                                          samples[ctrl]["ro"], to_deg))
                    used = True
            for attr, value in values.items():
                if attr in _ROTATE:
                    continue
                old = current[ctrl].get(attr)
                if old is None or abs(float(old) - float(value)) < 1e-7:
                    continue
                if not _settable("{}.{}".format(ctrl, attr)):
                    continue
                if isinstance(old, bool):
                    value = bool(round(value))
                elif isinstance(old, int):
                    value = int(round(value))
                self.channels.append((ctrl, "value", [attr], old, value, None, to_deg))
                used = True
            if used:
                self.controls += 1

    # -- values -----------------------------------------------------------
    def values_at(self, amount):
        """{plug: value} for *amount* (0..1)."""
        t = max(0.0, min(1.0, float(amount)))
        out = {}
        for ctrl, kind, attrs, start, target, ro, to_deg in self.channels:
            if kind == "rotate":
                rot = blend_rotation(start, target, ro, t)
                for i, attr in enumerate(_ROTATE):
                    if attr in attrs:
                        out["{}.{}".format(ctrl, attr)] = rot[i] / to_deg
            else:
                out["{}.{}".format(ctrl, attrs[0])] = blend_value(start, target, t)
        return out

    def _set(self, values):
        for plug, value in values.items():
            try:
                cmds.setAttr(plug, value)
            except Exception:
                pass

    # -- scene ------------------------------------------------------------
    def preview(self, amount):
        """Show *amount* without undo or keys (while dragging)."""
        self.amount = amount
        undo_on = cmds.undoInfo(query=True, state=True)
        auto_key = cmds.autoKeyframe(query=True, state=True)
        cmds.undoInfo(stateWithoutFlush=False)
        _set_auto_key(False)
        try:
            self._set(self.values_at(amount))
        finally:
            _set_auto_key(auto_key)
            cmds.undoInfo(stateWithoutFlush=undo_on)

    def cancel(self):
        """Put the pose back as it was before the blend."""
        self.preview(0.0)

    def commit(self, amount):
        """Keep *amount* as one undo step (Ctrl+Z gives the old pose back),
        keying animated channels if auto-key is on."""
        self.preview(0.0)
        if amount <= 0.0:
            return 0
        values = self.values_at(amount)
        plan = {}
        current = {}
        for plug, value in values.items():
            ctrl, attr = plug.rsplit(".", 1)
            plan.setdefault(ctrl, {})[attr] = value
            try:
                current.setdefault(ctrl, {})[attr] = cmds.getAttr(plug)
            except Exception:
                pass
        auto_key = cmds.autoKeyframe(query=True, state=True)
        _write_values(plan, current, auto_key, BLEND_TITLE)
        self.amount = amount
        return len(plan)


def blend_to_mirror(percent=100.0, selected_only=True):
    """Move the selected controls (or the whole character) *percent* of the
    way to their mirror pose, as one undo step."""
    blend = MirrorBlend(selected_only)
    if not blend.begin():
        _show_report("Nothing to blend", [blend.message], icon="information")
        return None
    count = blend.commit(max(0.0, min(100.0, float(percent))) / 100.0)
    _in_view("<hl>{}</hl>  {:.0f}%  {} control{}".format(
        BLEND_TITLE, percent, count, "" if count == 1 else "s"))
    return count


def _blend_whole_character():
    try:
        return bool(cmds.optionVar(query=OPT_BLEND_SCOPE))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Blend to Mirror window
# ---------------------------------------------------------------------------

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:                     # Maya 2024 and older, or no Qt
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
        from shiboken2 import wrapInstance
    except ImportError:
        QtWidgets = None

_ACCENT = "#e8b85a"
_BLEND_STYLE = """
QDialog { background-color: #262626; color: #d8d8d8;
          font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; font-size: 11px; }
QLabel { color: #d8d8d8; }
QLabel#Title { color: #f2f2f2; font-size: 15px; font-weight: 600; }
QLabel#Intro { color: #a8a8a8; }
QLabel#Section { color: #9a9a9a; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
QFrame#Rule { background-color: #3a3a3a; max-height: 1px; min-height: 1px; border: none; }
QLabel#Status { color: #a8a8a8; font-size: 10px; padding: 4px 8px;
                background-color: #1f1f1f; border-top: 1px solid #333333; }
QPushButton { background-color: #333333; color: #e6e6e6; border: 1px solid #424242;
              border-radius: 3px; padding: 4px 10px; min-height: 20px; }
QPushButton:hover { background-color: #3d3d3d; border-color: %(a)s; }
QPushButton:pressed { background-color: #2a2a2a; }
QPushButton:checked { background-color: #4a4232; border-color: %(a)s; color: #f6e3b8; }
""" % {"a": _ACCENT}

_blend_window = None


def show_blend():
    """Open the Blend to Mirror window."""
    global _blend_window
    if QtWidgets is None:
        return blend_to_mirror(50.0)
    try:
        if _blend_window is not None:
            _blend_window.isVisible()
    except RuntimeError:
        _blend_window = None
    if _blend_window is None:
        parent = None
        try:
            from maya import OpenMayaUI as omui
            parent = wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
        except Exception:
            pass
        _blend_window = _BlendWindow(parent)
    _blend_window.show()
    _blend_window.raise_()
    _blend_window.activateWindow()
    return _blend_window


if QtWidgets is not None:

    class _BlendTrack(QtWidgets.QWidget):
        """Drag anywhere along it: 0 % at the left is the pose as it is,
        100 % at the right its mirror. Release keeps the blend; Esc or
        right-click while dragging cancels it."""

        pressed = QtCore.Signal()
        moved = QtCore.Signal(float)
        released = QtCore.Signal(float)
        cancelled = QtCore.Signal()

        def __init__(self, parent=None):
            super(_BlendTrack, self).__init__(parent)
            self.value = 0.0
            self.dragging = False
            self.setMinimumHeight(40)
            self.setMinimumWidth(240)
            self.setCursor(QtCore.Qt.SizeHorCursor)
            self.setFocusPolicy(QtCore.Qt.StrongFocus)
            self._back = QtCore.QVariantAnimation(self) if hasattr(QtCore, "QVariantAnimation") else None
            if self._back is not None:
                self._back.setDuration(220)
                self._back.setEasingCurve(QtCore.QEasingCurve.OutCubic)
                self._back.valueChanged.connect(self._set_shown)

        def _groove(self):
            return QtCore.QRectF(12, self.height() / 2.0 - 5, self.width() - 24, 10)

        def _value_at(self, x):
            g = self._groove()
            return max(0.0, min(1.0, (x - g.left()) / max(1.0, g.width())))

        def _set_shown(self, v):
            self.value = float(v)
            self.update()

        def settle(self):
            """Slide the handle back to 0 % (the kept pose is the new start)."""
            if self._back is None:
                self._set_shown(0.0)
                return
            self._back.stop()
            self._back.setStartValue(float(self.value))
            self._back.setEndValue(0.0)
            self._back.start()

        def mousePressEvent(self, ev):
            if ev.button() == QtCore.Qt.RightButton and self.dragging:
                self.dragging = False
                self.cancelled.emit()
                self.settle()
                return
            if ev.button() != QtCore.Qt.LeftButton:
                return
            if self._back is not None:
                self._back.stop()
            self.dragging = True
            self.pressed.emit()
            if self.dragging:            # begin() may have refused
                self._set_shown(self._value_at(ev.position().x() if hasattr(ev, "position") else ev.x()))
                self.moved.emit(self.value)

        def mouseMoveEvent(self, ev):
            if self.dragging:
                self._set_shown(self._value_at(ev.position().x() if hasattr(ev, "position") else ev.x()))
                self.moved.emit(self.value)

        def mouseReleaseEvent(self, ev):
            if ev.button() == QtCore.Qt.LeftButton and self.dragging:
                self.dragging = False
                self.released.emit(self.value)
                self.settle()

        def keyPressEvent(self, ev):
            if ev.key() == QtCore.Qt.Key_Escape and self.dragging:
                self.dragging = False
                self.cancelled.emit()
                self.settle()
                return
            super(_BlendTrack, self).keyPressEvent(ev)

        def paintEvent(self, _ev):
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            g = self._groove()
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor("#1b1b1b"))
            p.drawRoundedRect(g, 5, 5)
            # quarter ticks
            p.setPen(QtGui.QPen(QtGui.QColor("#4a4a4a"), 1))
            for i in range(5):
                x = g.left() + g.width() * i / 4.0
                p.drawLine(QtCore.QPointF(x, g.bottom() + 4), QtCore.QPointF(x, g.bottom() + 8))
            fill = QtCore.QRectF(g.left(), g.top(), g.width() * self.value, g.height())
            if fill.width() > 0.5:
                grad = QtGui.QLinearGradient(g.topLeft(), g.topRight())
                grad.setColorAt(0.0, QtGui.QColor("#5c4c2c"))
                grad.setColorAt(1.0, QtGui.QColor(_ACCENT))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(grad)
                p.drawRoundedRect(fill, 5, 5)
            x = g.left() + g.width() * self.value
            p.setPen(QtGui.QPen(QtGui.QColor("#151515"), 1.5))
            p.setBrush(QtGui.QColor("#f2f2f2" if self.dragging else "#d8d8d8"))
            p.drawEllipse(QtCore.QPointF(x, g.center().y()), 8, 8)
            if self.dragging or self.value > 0.001:
                p.setPen(QtGui.QColor("#f2f2f2"))
                f = QtGui.QFont(self.font())
                f.setBold(True)
                p.setFont(f)
                text = "{:.0f}%".format(self.value * 100.0)
                fm = QtGui.QFontMetrics(f)
                w = fm.horizontalAdvance(text) if hasattr(fm, "horizontalAdvance") else fm.width(text)
                tx = max(0.0, min(self.width() - w, x - w / 2.0))
                p.drawText(QtCore.QPointF(tx, g.top() - 5), text)
            p.end()

    class _BlendWindow(QtWidgets.QDialog):
        def __init__(self, parent=None):
            super(_BlendWindow, self).__init__(parent)
            self.setObjectName("atkMirrorBlendWindow")
            self.setWindowTitle(BLEND_TITLE)
            # setWindowFlag keeps the close button ("flags & ~hint" drops it)
            self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
            self.setStyleSheet(_BLEND_STYLE)
            self.setMinimumWidth(400)
            self.blend = None

            outer = QtWidgets.QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)
            body = QtWidgets.QVBoxLayout()
            body.setContentsMargins(14, 12, 14, 12)
            body.setSpacing(8)
            outer.addLayout(body)

            title = QtWidgets.QLabel(BLEND_TITLE)
            title.setObjectName("Title")
            body.addWidget(title)
            intro = QtWidgets.QLabel(
                "Drag to move the pose toward its mirror image: 0% is the pose "
                "as it is, 100% is Mirror Pose. Release to keep it (one undo "
                "step); Esc or right-click while dragging cancels.")
            intro.setObjectName("Intro")
            intro.setWordWrap(True)
            body.addWidget(intro)

            body.addLayout(self._section("CONTROLS"))
            scope = QtWidgets.QHBoxLayout()
            self.b_sel = QtWidgets.QPushButton("Selected Controls")
            self.b_sel.setToolTip("Only the selected controls move, each toward "
                                  "the mirror of its partner (one hand into the "
                                  "other hand's pose).")
            self.b_all = QtWidgets.QPushButton("Whole Character")
            self.b_all.setToolTip("Every control of the character: both sides "
                                  "swap gradually.")
            group = QtWidgets.QButtonGroup(self)
            for b in (self.b_sel, self.b_all):
                b.setCheckable(True)
                group.addButton(b)
                scope.addWidget(b)
            (self.b_all if _blend_whole_character() else self.b_sel).setChecked(True)
            self.b_all.toggled.connect(self._scope_changed)
            body.addLayout(scope)

            body.addLayout(self._section("BLEND"))
            self.track = _BlendTrack()
            self.track.setToolTip("Drag: 0% is the pose as it is, 100% its mirror.")
            self.track.pressed.connect(self._begin)
            self.track.moved.connect(self._preview)
            self.track.released.connect(self._commit)
            self.track.cancelled.connect(self._cancel)
            body.addWidget(self.track)
            quick = QtWidgets.QHBoxLayout()
            for pct in (25, 50, 75, 100):
                b = QtWidgets.QPushButton("{}%".format(pct))
                b.setToolTip("Move {}% of the way to the mirror pose.".format(pct))
                b.clicked.connect(lambda _c=False, v=pct: self._quick(v))
                quick.addWidget(b)
            body.addLayout(quick)

            self.status = QtWidgets.QLabel("Select controls, then drag.")
            self.status.setObjectName("Status")
            self.status.setWordWrap(True)
            outer.addWidget(self.status)

        def _section(self, text):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(6)
            label = QtWidgets.QLabel(text)
            label.setObjectName("Section")
            rule = QtWidgets.QFrame()
            rule.setObjectName("Rule")
            rule.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            row.addWidget(label)
            row.addWidget(rule, 1)
            return row

        def _whole(self):
            return self.b_all.isChecked()

        def _scope_changed(self, whole):
            try:
                cmds.optionVar(intValue=(OPT_BLEND_SCOPE, int(bool(whole))))
            except Exception:
                pass

        def _begin(self):
            self.blend = MirrorBlend(selected_only=not self._whole())
            try:
                ok = self.blend.begin()
            except Exception as exc:
                ok = False
                self.blend.message = "Could not solve the mirror: {}".format(exc)
            if not ok:
                self.status.setText(self.blend.message)
                self.blend = None
                self.track.dragging = False
                return
            self.status.setText("Blending {}.".format(self.blend.message))

        def _preview(self, value):
            if self.blend is not None:
                self.blend.preview(value)
                self.status.setText("{:.0f}%  ·  {}".format(value * 100.0, self.blend.message))

        def _commit(self, value):
            if self.blend is None:
                return
            try:
                count = self.blend.commit(value)
            except Exception as exc:
                self.blend.cancel()
                self.status.setText("Could not blend: {}".format(exc))
                count = None
            if count:
                self.status.setText("Kept {:.0f}% of the mirror on {} control{}. "
                                    "Ctrl+Z undoes it.".format(
                                        value * 100.0, count, "" if count == 1 else "s"))
            elif count == 0:
                self.status.setText("Nothing changed.")
            self.blend = None

        def _cancel(self):
            if self.blend is not None:
                self.blend.cancel()
                self.blend = None
                self.status.setText("Cancelled: the pose is as it was.")

        def _quick(self, pct):
            blend = MirrorBlend(selected_only=not self._whole())
            if not blend.begin():
                self.status.setText(blend.message)
                return
            count = blend.commit(pct / 100.0)
            self.status.setText("Moved {} control{} {}% of the way to the mirror. "
                                "Ctrl+Z undoes it.".format(
                                    count, "" if count == 1 else "s", pct))
