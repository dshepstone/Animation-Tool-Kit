"""Arc Tracer core: the maths and rules behind the trails (no Maya, no Qt).

Arc Tracer draws a trail of where an object (or a point on it) is on every
frame, so arcs, spacing and easing can be read straight in the viewport.

Matrices are Maya-style 4x4 row-major lists (16 floats), points are row
vectors: ``world = local * matrix``.  Everything here is plain Python so it
can be unit-tested without Maya.
"""

import math

# ---------------------------------------------------------------------------
# Toolbar click: modifier keys -> action
# ---------------------------------------------------------------------------
# Every action is also a toolbar variant button and a right-click menu item.
ACTIONS = (
    # (action,       label,                       shift, ctrl,  alt)
    ("toggle",      "Toggle Arc Trail",            False, False, False),
    ("create",      "Create Arc Trail",            True,  False, False),
    ("remove",      "Remove Arc Trails",           False, True,  False),
    ("camera",      "Arc Trail in Camera Space",   True,  True,  False),
    ("offset",      "Offset Arc Trail",            False, False, True),
    ("tracking",    "Arc Trail Orientation Tracking", True, False, True),
    ("range",       "Set Arc Trail Range",         False, True,  True),
    ("style",       "Cycle Arc Trail Style",       True,  True,  True),
)

# Actions with no modifier-click (every combination is taken): their own
# toolbar button and a right-click menu item only.
EXTRA_ACTIONS = (
    ("visibility",  "Hide / Show Arc Trails"),
)

SHORTCUTS = {
    "create": "Shift+Click",
    "remove": "Ctrl+Click",
    "camera": "Ctrl+Shift+Click",
    "offset": "Alt+Click",
    "tracking": "Alt+Shift+Click",
    "range": "Ctrl+Alt+Click",
    "style": "Ctrl+Alt+Shift+Click",
}


def action_for_modifiers(shift=False, ctrl=False, alt=False):
    """The action a click with these modifier keys runs."""
    for action, _label, s, c, a in ACTIONS:
        if (bool(shift), bool(ctrl), bool(alt)) == (s, c, a):
            return action
    return "toggle"


def action_label(action):
    for name, label, _s, _c, _a in ACTIONS:
        if name == action:
            return label
    for name, label in EXTRA_ACTIONS:
        if name == action:
            return label
    return action


# ---------------------------------------------------------------------------
# Frame ranges
# ---------------------------------------------------------------------------
RANGE_MODES = ("playback", "around", "custom")
AROUND_DEFAULT = 12
AROUND_MIN, AROUND_MAX = 1, 500
STEP_MIN, STEP_MAX = 0.25, 10.0


def clamp(value, lo, hi):
    return min(max(value, lo), hi)


def trail_frames(mode, playback, current, around=AROUND_DEFAULT, custom=None, step=1.0):
    """Frames the trail samples, in order.

    mode      -- "playback" (the Time Slider range), "around" (``around``
                 frames either side of the current frame, follows the time)
                 or "custom" (``custom`` = (start, end))
    playback  -- (start, end) of the playback range
    """
    step = clamp(float(step or 1.0), STEP_MIN, STEP_MAX)
    if mode == "around":
        half = clamp(int(around), AROUND_MIN, AROUND_MAX)
        start, end = current - half, current + half
    elif mode == "custom" and custom:
        start, end = custom
    else:
        start, end = playback
    start, end = float(start), float(end)
    if end < start:
        start, end = end, start
    count = int(math.floor((end - start) / step + 1e-6)) + 1
    count = min(count, 5000)
    return [round(start + i * step, 4) for i in range(count)]


# ---------------------------------------------------------------------------
# Matrices
# ---------------------------------------------------------------------------
IDENTITY = [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def mat_mult(a, b):
    """a * b (apply a, then b, with row vectors)."""
    out = [0.0] * 16
    for r in range(4):
        for c in range(4):
            out[r * 4 + c] = sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4))
    return out


def mat_inverse(m):
    """Inverse of a 4x4 matrix (Gauss-Jordan); identity when singular."""
    a = [list(m[r * 4:r * 4 + 4]) + [1.0 if r == c else 0.0 for c in range(4)]
         for r in range(4)]
    for col in range(4):
        pivot = max(range(col, 4), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return list(IDENTITY)
        a[col], a[pivot] = a[pivot], a[col]
        p = a[col][col]
        a[col] = [v / p for v in a[col]]
        for r in range(4):
            if r != col:
                f = a[r][col]
                if f:
                    a[r] = [v - f * w for v, w in zip(a[r], a[col])]
    return [a[r][4 + c] for r in range(4) for c in range(4)]


def point_times_matrix(p, m):
    x, y, z = p
    w = x * m[3] + y * m[7] + z * m[11] + m[15]
    w = w if abs(w) > 1e-12 else 1.0
    return ((x * m[0] + y * m[4] + z * m[8] + m[12]) / w,
            (x * m[1] + y * m[5] + z * m[9] + m[13]) / w,
            (x * m[2] + y * m[6] + z * m[10] + m[14]) / w)


def translation(m):
    return (m[12], m[13], m[14])


def camera_space_points(world_points, camera_matrices, camera_now):
    """Re-express a trail as the camera saw it.

    Each frame's position is taken into that frame's camera space, then put
    back into the world with the camera as it is now.  A moving camera then
    shows the arcs the audience sees in the shot rather than world arcs.
    """
    out = []
    for p, cam in zip(world_points, camera_matrices):
        local = point_times_matrix(p, mat_inverse(cam))
        out.append(point_times_matrix(local, camera_now))
    return out


def track_point(local_offset, world_matrices):
    """World positions of a point fixed on the object (orientation tracking)."""
    return [point_times_matrix(local_offset, m) for m in world_matrices]


def default_tracking_offset(bbox_size, axis="z"):
    """Local offset for orientation tracking: along ``axis``, about the
    object's size away from its pivot, so rotations draw visible arcs."""
    size = max(float(bbox_size or 0.0), 0.0)
    dist = size * 0.75 if size > 1e-6 else 10.0
    vec = {"x": (dist, 0.0, 0.0), "y": (0.0, dist, 0.0), "z": (0.0, 0.0, dist),
           "-x": (-dist, 0.0, 0.0), "-y": (0.0, -dist, 0.0), "-z": (0.0, 0.0, -dist)}
    return vec.get(axis, vec["z"])


# ---------------------------------------------------------------------------
# Styles and colours
# ---------------------------------------------------------------------------
# Each style: line on/off, frame dots on/off, key markers, frame numbers on
# keys, fade away from the current frame.
STYLES = (
    ("classic",  "Line + frame dots", dict(line=True,  dots=True,  keys=True, numbers=False, fade=False)),
    ("spacing",  "Frame dots only",   dict(line=False, dots=True,  keys=True, numbers=True,  fade=False)),
    ("line",     "Line only",         dict(line=True,  dots=False, keys=True, numbers=False, fade=False)),
    ("ghost",    "Fading line",       dict(line=True,  dots=True,  keys=True, numbers=False, fade=True)),
)
STYLE_NAMES = tuple(s[0] for s in STYLES)


def style_flags(name):
    for key, _label, flags in STYLES:
        if key == name:
            return dict(flags)
    return dict(STYLES[0][2])


def style_label(name):
    for key, label, _flags in STYLES:
        if key == name:
            return label
    return STYLES[0][1]


def next_style(name):
    if name not in STYLE_NAMES:
        return STYLE_NAMES[0]
    return STYLE_NAMES[(STYLE_NAMES.index(name) + 1) % len(STYLE_NAMES)]


# Trail colours handed out in turn, so several trails stay readable.
PALETTE = (
    ((0.20, 0.85, 0.95), (0.95, 0.55, 0.20)),   # cyan past, orange future
    ((0.55, 0.95, 0.35), (0.95, 0.35, 0.65)),
    ((0.95, 0.85, 0.25), (0.45, 0.60, 1.00)),
    ((0.85, 0.50, 1.00), (0.35, 0.95, 0.70)),
)


def palette_colors(index):
    return PALETTE[int(index) % len(PALETTE)]


def frame_colors(frames, current, past, future, fade=False, now=(1.0, 1.0, 1.0)):
    """RGBA colour for each frame of a trail.

    Frames before the current frame take ``past``, after it ``future`` and
    the current frame ``now``.  With ``fade`` the trail fades out with
    distance from the current frame.
    """
    if not frames:
        return []
    span = max(max(abs(f - current) for f in frames), 1.0)
    out = []
    for f in frames:
        if abs(f - current) < 1e-3:
            rgb = now
        else:
            rgb = past if f < current else future
        alpha = 1.0
        if fade:
            alpha = max(0.08, 1.0 - abs(f - current) / span)
        out.append((rgb[0], rgb[1], rgb[2], alpha))
    return out


def nearest_index(frames, current):
    """Index of the frame closest to ``current`` (None for no frames)."""
    if not frames:
        return None
    return min(range(len(frames)), key=lambda i: abs(frames[i] - current))


def spacing_report(points):
    """Distance travelled between consecutive samples (for the Script Editor)."""
    out = []
    for a, b in zip(points, points[1:]):
        out.append(math.sqrt(sum((b[i] - a[i]) ** 2 for i in range(3))))
    return out
