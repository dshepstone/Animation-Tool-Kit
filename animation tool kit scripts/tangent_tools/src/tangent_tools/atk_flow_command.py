"""Undoable Maya command for dense, variable-angle Flow tangents.

Only edits existing keys. The change cache lives in Maya's undo queue and
the scene contains ordinary animation curves with no custom node dependency.
"""
import json

from maya.api import OpenMaya as om
from maya.api import OpenMayaAnim as oma


def maya_useNewAPI():
    pass


class FlowCommand(om.MPxCommand):
    def doIt(self, args):
        plans = json.loads(args.asString(0))
        self.change = oma.MAnimCurveChange()
        # MAnimCurveChange alone can leave formerly broken handles locked
        # after undo. Keep the original unlocked indices for explicit replay.
        self.broken = []
        changed = 0
        try:
            for curve, runs in plans.items():
                node = om.MSelectionList().add(curve).getDependNode(0)
                fn = oma.MFnAnimCurve(node)
                for first, last, degrees in runs:
                    angle = om.MAngle(degrees, om.MAngle.kDegrees)
                    for index in range(first, last + 1):
                        if not fn.tangentsLocked(index):
                            self.broken.append((fn, index))
                        if fn.isWeighted:
                            weights = [fn.getTangentAngleWeight(index, side)[1]
                                       for side in (True, False)]
                        else:
                            weights = (1.0, 1.0)
                        fn.setTangent(index, angle, weights[0], True, self.change)
                        fn.setTangent(index, angle, weights[1], False, self.change)
                        changed += 1
            for fn, index in self.broken:
                fn.setTangentsLocked(index, True)
        except Exception:
            self.undoIt()
            raise
        self.setResult(changed)

    def isUndoable(self):
        return True

    def undoIt(self):
        for fn, index in self.broken:
            fn.setTangentsLocked(index, False)
        self.change.undoIt()

    def redoIt(self):
        self.change.redoIt()
        for fn, index in self.broken:
            fn.setTangentsLocked(index, True)


def initializePlugin(obj):
    om.MFnPlugin(obj, "ATK", "1.0", "Any").registerCommand("atkFlowTangents", FlowCommand)


def uninitializePlugin(obj):
    om.MFnPlugin(obj).deregisterCommand("atkFlowTangents")
