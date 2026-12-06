"""Arc Tracer trail node: a Viewport 2.0 locator that draws one trail.

Maya plug-in (Python API 2.0).  The node only draws; ``arc_tracer.py``
samples the animation and writes the results into the node's attributes:

    points     sampled positions (object space of the trail's transform, so
               moving the transform offsets the whole trail)
    frames     frame of each point
    keyFrames  frames that hold a key (drawn as larger squares)
    style, lineWidth, pointSize, pastColor, futureColor, drawOnTop

The current frame is read at draw time, so the "now" marker and the past /
future colours follow the Time Slider without the trail being resampled.

Trail nodes are created with doNotWrite, so they never end up in saved
scenes and the plug-in is never required to open a file.
"""

import sys

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import maya.api.OpenMayaUI as omui
import maya.api.OpenMayaRender as omr

try:
    import arc_tracer_core as core
except ImportError:                      # plug-in folder not on sys.path yet
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import arc_tracer_core as core


def maya_useNewAPI():
    """Tell Maya this plug-in uses the Python API 2.0."""


NODE_NAME = "atkArcTrail"
# 0x00000000 - 0x0007ffff is set aside for plug-ins used in-house; the node
# is never saved (doNotWrite), so the id only has to be unique in a session.
NODE_ID = om.MTypeId(0x0007F3A1)
DRAW_CLASSIFICATION = "drawdb/geometry/atkArcTrail"
DRAW_REGISTRANT = "atkArcTrailPlugin"

STYLE_INDEX = {name: i for i, name in enumerate(core.STYLE_NAMES)}


class ArcTrailNode(omui.MPxLocatorNode):
    a_points = None
    a_frames = None
    a_keys = None
    a_style = None
    a_line_width = None
    a_point_size = None
    a_past = None
    a_future = None
    a_on_top = None
    a_numbers = None

    def __init__(self):
        omui.MPxLocatorNode.__init__(self)

    @staticmethod
    def creator():
        return ArcTrailNode()

    @staticmethod
    def initialize():
        typed = om.MFnTypedAttribute()
        num = om.MFnNumericAttribute()
        enum = om.MFnEnumAttribute()

        ArcTrailNode.a_points = typed.create("points", "pts", om.MFnData.kPointArray)
        typed.storable = False
        ArcTrailNode.a_frames = typed.create("frames", "frm", om.MFnData.kDoubleArray)
        typed.storable = False
        ArcTrailNode.a_keys = typed.create("keyFrames", "kfr", om.MFnData.kDoubleArray)
        typed.storable = False

        ArcTrailNode.a_style = enum.create("trailStyle", "tst", 0)
        for i, name in enumerate(core.STYLE_NAMES):
            enum.addField(name, i)
        enum.keyable = False
        enum.channelBox = True

        ArcTrailNode.a_line_width = num.create("lineWidth", "lwd", om.MFnNumericData.kFloat, 2.0)
        num.setMin(0.5)
        num.setMax(12.0)
        num.channelBox = True
        ArcTrailNode.a_point_size = num.create("pointSize", "psz", om.MFnNumericData.kFloat, 5.0)
        num.setMin(1.0)
        num.setMax(30.0)
        num.channelBox = True
        ArcTrailNode.a_past = num.createColor("pastColor", "pcl")
        num.default = core.PALETTE[0][0]
        ArcTrailNode.a_future = num.createColor("futureColor", "fcl")
        num.default = core.PALETTE[0][1]
        ArcTrailNode.a_on_top = num.create("drawOnTop", "dot", om.MFnNumericData.kBoolean, True)
        num.channelBox = True
        ArcTrailNode.a_numbers = num.create("showFrameNumbers", "sfn", om.MFnNumericData.kBoolean, False)
        num.channelBox = True

        for attr in (ArcTrailNode.a_points, ArcTrailNode.a_frames, ArcTrailNode.a_keys,
                     ArcTrailNode.a_style, ArcTrailNode.a_line_width, ArcTrailNode.a_point_size,
                     ArcTrailNode.a_past, ArcTrailNode.a_future, ArcTrailNode.a_on_top,
                     ArcTrailNode.a_numbers):
            ArcTrailNode.addAttribute(attr)

    def isBounded(self):
        return True

    def boundingBox(self):
        box = om.MBoundingBox()
        points = _read_points(om.MFnDependencyNode(self.thisMObject()))
        for p in points or ():
            box.expand(p)
        if box.width == 0 and box.height == 0 and box.depth == 0:
            box.expand(om.MPoint(-0.5, -0.5, -0.5))
            box.expand(om.MPoint(0.5, 0.5, 0.5))
        return box


# ---------------------------------------------------------------------------
# Viewport 2.0 drawing
# ---------------------------------------------------------------------------
def _new_user_data():
    try:
        return _TrailData(False)
    except TypeError:
        return _TrailData()


class _TrailData(om.MUserData):
    def __init__(self, *args):
        om.MUserData.__init__(self, *args)
        self.points = om.MPointArray()
        self.frames = []
        self.keys = set()
        self.current = 0.0
        self.flags = core.style_flags(core.STYLE_NAMES[0])
        self.line_width = 2.0
        self.point_size = 5.0
        self.past = core.PALETTE[0][0]
        self.future = core.PALETTE[0][1]
        self.on_top = True
        self.numbers = False


def _read_array(node, attr, fn_cls):
    """Copy of an array attribute's value (None when it cannot be read).

    ``MFn*ArrayData.array()`` returns a reference into the data object, which
    is freed with the MObject ``asMObject()`` returned.  Reading it inline
    (``fn(plug.asMObject()).array()``) gave an empty point array in Maya
    2027, so the trail drew nothing and its bounding box stayed a unit cube
    at the origin.  Keep the data object alive and copy the values out.
    """
    try:
        data = node.findPlug(attr, False).asMObject()
        if data.isNull():
            return None
        values = fn_cls(data).array()
        if fn_cls is om.MFnPointArrayData:
            return om.MPointArray(values)
        return list(values)
    except Exception:
        return None


def _read_points(node):
    return _read_array(node, "points", om.MFnPointArrayData)


def _read_color(node, attr):
    plug = node.findPlug(attr, False)
    return tuple(plug.child(i).asFloat() for i in range(3))


class ArcTrailDrawOverride(omr.MPxDrawOverride):
    def __init__(self, obj):
        # isAlwaysDirty: re-prepare every refresh so the current-frame
        # marker follows the Time Slider.
        omr.MPxDrawOverride.__init__(self, obj, None, True)

    @staticmethod
    def creator(obj):
        return ArcTrailDrawOverride(obj)

    def supportedDrawAPIs(self):
        return omr.MRenderer.kAllDevices

    def hasUIDrawables(self):
        return True

    def isBounded(self, objPath, cameraPath):
        return True

    def boundingBox(self, objPath, cameraPath):
        box = om.MBoundingBox()
        node = om.MFnDependencyNode(objPath.node())
        points = _read_array(node, "points", om.MFnPointArrayData)
        if points:
            for p in points:
                box.expand(p)
        else:
            box.expand(om.MPoint(-0.5, -0.5, -0.5))
            box.expand(om.MPoint(0.5, 0.5, 0.5))
        return box

    def prepareForDraw(self, objPath, cameraPath, frameContext, oldData):
        data = oldData if isinstance(oldData, _TrailData) else _new_user_data()
        node = om.MFnDependencyNode(objPath.node())
        points = _read_array(node, "points", om.MFnPointArrayData)
        frames = _read_array(node, "frames", om.MFnDoubleArrayData)
        keys = _read_array(node, "keyFrames", om.MFnDoubleArrayData)
        data.points = points if points is not None else om.MPointArray()
        data.frames = list(frames) if frames is not None else []
        data.keys = set(round(k, 3) for k in (keys or ()))
        data.current = oma.MAnimControl.currentTime().value
        style = node.findPlug("trailStyle", False).asInt()
        data.flags = core.style_flags(core.STYLE_NAMES[style % len(core.STYLE_NAMES)])
        data.line_width = node.findPlug("lineWidth", False).asFloat()
        data.point_size = node.findPlug("pointSize", False).asFloat()
        data.past = _read_color(node, "pastColor")
        data.future = _read_color(node, "futureColor")
        data.on_top = node.findPlug("drawOnTop", False).asBool()
        data.numbers = node.findPlug("showFrameNumbers", False).asBool()
        return data

    def addUIDrawables(self, objPath, drawManager, frameContext, data):
        if not isinstance(data, _TrailData) or len(data.points) == 0:
            return
        n = min(len(data.points), len(data.frames))
        if n == 0:
            return
        frames = data.frames[:n]
        rgba = core.frame_colors(frames, data.current, data.past, data.future,
                                 fade=data.flags["fade"])
        colors = om.MColorArray()
        for c in rgba:
            colors.append(om.MColor(c))
        points = om.MPointArray()
        for i in range(n):
            points.append(data.points[i])

        drawManager.beginDrawable(omr.MUIDrawManager.kSelectable)
        xray = data.on_top and hasattr(drawManager, "beginDrawInXray")
        if xray:
            drawManager.beginDrawInXray()
        drawManager.setDepthPriority(5)

        if data.flags["line"] and n > 1:
            drawManager.setLineWidth(data.line_width)
            drawManager.mesh(omr.MUIDrawManager.kLineStrip, points, None, colors)

        if data.flags["dots"]:
            drawManager.setPointSize(data.point_size)
            drawManager.mesh(omr.MUIDrawManager.kPoints, points, None, colors)

        if data.flags["keys"] and data.keys:
            key_pts = om.MPointArray()
            key_cols = om.MColorArray()
            for i, f in enumerate(frames):
                if round(f, 3) in data.keys:
                    key_pts.append(points[i])
                    key_cols.append(om.MColor((1.0, 1.0, 1.0, rgba[i][3])))
            if len(key_pts):
                drawManager.setPointSize(data.point_size * 2.0)
                drawManager.mesh(omr.MUIDrawManager.kPoints, key_pts, None, key_cols)
                drawManager.setPointSize(data.point_size * 1.3)
                inner = om.MColorArray()
                for i, f in enumerate(frames):
                    if round(f, 3) in data.keys:
                        inner.append(om.MColor(rgba[i]))
                drawManager.mesh(omr.MUIDrawManager.kPoints, key_pts, None, inner)

        now = core.nearest_index(frames, data.current)
        if now is not None and abs(frames[now] - data.current) < 0.51:
            drawManager.setColor(om.MColor((1.0, 1.0, 1.0, 1.0)))
            drawManager.setPointSize(data.point_size * 2.6)
            drawManager.point(points[now])

        # Frame numbers: every frame with Show Frame Numbers on, else the
        # keys in styles that label them.
        label_all = data.numbers
        if label_all or data.flags["numbers"]:
            drawManager.setFontSize(omr.MUIDrawManager.kSmallFontSize)
            drawManager.setColor(om.MColor((0.92, 0.92, 0.92, 1.0)))
            for i, f in enumerate(frames):
                if label_all or round(f, 3) in data.keys:
                    label = str(int(f)) if float(f).is_integer() else "%.2f" % f
                    drawManager.text(points[i], "  " + label, omr.MUIDrawManager.kLeft)

        if xray:
            drawManager.endDrawInXray()
        drawManager.endDrawable()


# ---------------------------------------------------------------------------
# Plug-in registration
# ---------------------------------------------------------------------------
def initializePlugin(mobject):
    plugin = om.MFnPlugin(mobject, "Animation Tool Kit", "1.0.0", "Any")
    plugin.registerNode(NODE_NAME, NODE_ID, ArcTrailNode.creator, ArcTrailNode.initialize,
                        om.MPxNode.kLocatorNode, DRAW_CLASSIFICATION)
    omr.MDrawRegistry.registerDrawOverrideCreator(
        DRAW_CLASSIFICATION, DRAW_REGISTRANT, ArcTrailDrawOverride.creator)


def uninitializePlugin(mobject):
    plugin = om.MFnPlugin(mobject)
    omr.MDrawRegistry.deregisterDrawOverrideCreator(DRAW_CLASSIFICATION, DRAW_REGISTRANT)
    plugin.deregisterNode(NODE_ID)
