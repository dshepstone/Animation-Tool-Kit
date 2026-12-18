"""Follow Maya keyframe deltas without adding commands to the undo queue.

API 1.0 is intentional: it exposes the MFnKeyframeDelta function sets on all
supported Maya versions. Callbacks are owned by KeyTracker and removed on stop.
"""
import json
from contextlib import contextmanager


def follow_edits(marks, events, removed, key_times, restoring=False):
    """Apply exact key edits; batches move from a snapshot to avoid collisions.

    Events are (operation, curve UUID, old time token, new time token). Deleted
    records live only in the session's undo history, never in the saved marks.
    key_times includes unlabelled keys so overlapping group moves are distinct
    from successive moves of the same key before Maya's next idle event.
    """
    marks = dict(marks)
    pending = []
    sources, destinations = set(), set()

    def identity(uuid, time):
        return uuid + "@" + time

    def commit_moves():
        if not pending:
            return
        previous = {}
        for uuid, old, new in pending:
            key = identity(uuid, old)
            previous[key] = marks.pop(key, None)
            key_times.setdefault(uuid, set()).discard(old)
        for uuid, old, new in pending:
            label = previous.get(identity(uuid, old))
            if label is not None:
                marks[identity(uuid, new)] = label
            key_times.setdefault(uuid, set()).add(new)
        pending.clear()
        sources.clear()
        destinations.clear()

    for operation, uuid, old, new in events:
        if operation == "move":
            if old == new:
                continue
            source = (uuid, old)
            if source in sources or (source in destinations and old not in key_times.get(uuid, ())):
                commit_moves()
            sources.add(source)
            destinations.add((uuid, new))
            pending.append((uuid, old, new))
            continue
        commit_moves()
        token = old if operation == "remove" else new
        key = identity(uuid, token)
        if operation == "remove":
            label = marks.pop(key, None)
            if label is not None or removed.get(key):
                removed.setdefault(key, []).append(label)
            key_times.setdefault(uuid, set()).discard(token)
        elif operation == "add":
            # A newly created key never inherits a deleted key's old label.
            if restoring and removed.get(key):
                marks.pop(key, None)
                label = removed[key].pop()
                if not removed[key]:
                    del removed[key]
                if label is not None:
                    marks[key] = label
            elif not restoring:
                marks.pop(key, None)
            key_times.setdefault(uuid, set()).add(token)
    commit_moves()
    return marks


class KeyTracker:
    def __init__(self, store, cmds):
        import maya.OpenMaya as om
        import maya.OpenMayaAnim as oma
        self.om, self.oma = om, oma
        self.store, self.cmds = store, cmds
        self.callbacks = []
        self.key_callback = None
        self.revision = 0
        self.removed = {}
        self.deleted_curves = {}
        self.key_times = {}
        self.suspended = False
        self.restoring = False
        self._busy = False
        self._last_error = None

    @staticmethod
    def token(time):
        import maya.OpenMaya as om
        return "%.9f" % time.asUnits(om.MTime.kSeconds)

    def _warning(self, exc):
        if str(exc) != self._last_error:
            self.cmds.warning("Timeline Ticks tracking: " + str(exc))
            self._last_error = str(exc)

    def _write(self, marks):
        node = self.store.node()
        if node is None:
            return
        # No cmds.setAttr here: the user's key edit must remain the next Undo.
        selection = self.om.MSelectionList()
        selection.add(node)
        obj = self.om.MObject()
        selection.getDependNode(0, obj)
        plug = self.om.MFnDependencyNode(obj).findPlug("atkTimelineTicks", False)
        self.invalidate()
        plug.setString(json.dumps({"version": 1, "marks": marks}, sort_keys=True))

    def invalidate(self, *args):
        self.revision += 1

    def capture(self):
        """Snapshot all keys on annotated curves, including unselected curves."""
        self.invalidate()
        active = {key.split("@", 1)[0] for key in self.store.read()}
        # Undo of the last deleted mark still requires its curve snapshot.
        retained = {key.split("@", 1)[0] for key in self.removed}
        for uuid in self.key_times.keys() - active - retained:
            del self.key_times[uuid]
        for uuid in active:
            if uuid in self.key_times:
                continue
            nodes = self.cmds.ls(uuid) or []
            if nodes:
                times = self.cmds.keyframe(nodes[0], q=True, timeChange=True) or []
                self.key_times[uuid] = {"%.9f" % self.om.MTime(t, self.om.MTime.uiUnit()).asUnits(
                    self.om.MTime.kSeconds) for t in times}

        # Maya accumulates expensive deltas even if the callback returns
        # immediately. Listen only while marks or undo records need tracking.
        if self.key_times and self.key_callback is None:
            self.flush()
            self.key_callback = self.oma.MAnimMessage.addAnimKeyframeEditedCallback(self._edited)
        elif not self.key_times:
            self._disconnect_keys()

    @contextmanager
    def tangent_edit(self):
        """Skip delta generation only for synchronous tangent-only edits."""
        self.flush()
        connected = self.key_callback is not None
        if connected:
            self._disconnect_keys()
        try:
            yield
        finally:
            if connected and self.callbacks and self.key_callback is None:
                self.key_callback = self.oma.MAnimMessage.addAnimKeyframeEditedCallback(self._edited)

    def _disconnect_keys(self):
        if self.key_callback is not None:
            self.om.MMessage.removeCallback(self.key_callback)
            self.key_callback = None

    def start(self):
        if self.callbacks:
            return self
        self.flush()  # Do not replay edits that happened before tracking began.
        om = self.om
        try:
            from maya.api.OpenMaya import MEventMessage
            events = MEventMessage.getEventNames()
            for event in ("SelectionChanged", "playbackRangeChanged", "timeUnitChanged"):
                if event in events:
                    self.callbacks.append(om.MEventMessage.addEventCallback(event, self.invalidate))
            self.callbacks.append(om.MEventMessage.addEventCallback("Undo", self._undo_redo))
            self.callbacks.append(om.MEventMessage.addEventCallback("Redo", self._undo_redo))
            self.callbacks.append(om.MDGMessage.addNodeRemovedCallback(self._node_removed, "animCurve"))
            self.callbacks.append(om.MDGMessage.addNodeAddedCallback(self._node_added, "animCurve"))
            for event in (om.MSceneMessage.kBeforeNew, om.MSceneMessage.kBeforeOpen,
                          om.MSceneMessage.kBeforeImport):
                self.callbacks.append(om.MSceneMessage.addCallback(event, self._before_scene))
            for event in (om.MSceneMessage.kAfterNew, om.MSceneMessage.kAfterOpen,
                          om.MSceneMessage.kAfterImport):
                self.callbacks.append(om.MSceneMessage.addCallback(event, self._after_scene))
            self.callbacks.append(om.MSceneMessage.addCallback(om.MSceneMessage.kBeforeSave, self.flush))
            self.capture()
        except Exception:
            self.stop()
            raise
        return self

    def stop(self):
        self.flush()
        self._disconnect_keys()
        for callback in self.callbacks:
            self.om.MMessage.removeCallback(callback)
        self.callbacks.clear()

    def flush(self, *args):
        if not self._busy:
            self.oma.MAnimMessage.flushAnimKeyframeEditedCallbacks()

    def _undo_redo(self, *args):
        self.restoring = True
        try:
            self.flush()
            self.capture()
        except Exception as exc:
            self._warning(exc)
        finally:
            self.restoring = False

    def _before_scene(self, *args):
        self.flush()
        self.suspended = True

    def _after_scene(self, *args):
        self.flush()  # Discard deltas emitted by reading a file.
        self.removed.clear()
        self.deleted_curves.clear()
        self.key_times.clear()
        self.suspended = False
        try:
            self.capture()
        except Exception as exc:
            self._warning(exc)

    def _edited(self, deltas, *args):
        if self.suspended or self._busy or not self.key_times:
            return
        self._busy = True
        try:
            events = []
            fn = self.om.MFn
            relevant = (fn.kKeyframeDeltaMove, fn.kKeyframeDeltaAddRemove,
                        fn.kKeyframeDeltaBlockAddRemove)
            for index in range(deltas.length()):
                obj = deltas[index]
                kind = obj.apiType()
                if kind not in relevant:
                    continue
                base = self.oma.MFnKeyframeDelta(obj)
                try:
                    uuid = self.om.MFnDependencyNode(base.paramCurve()).uuid().asString()
                except RuntimeError:
                    continue  # A deleted curve is handled by the DG callback.
                if uuid not in self.key_times or uuid in self.deleted_curves:
                    continue
                if kind == self.om.MFn.kKeyframeDeltaMove:
                    change = self.oma.MFnKeyframeDeltaMove(obj)
                    events.append(("move", uuid, self.token(change.previousTime()),
                                   self.token(change.currentTime())))
                elif kind == self.om.MFn.kKeyframeDeltaAddRemove:
                    change = self.oma.MFnKeyframeDeltaAddRemove(obj)
                    token = self.token(change.time())
                    if change.deltaType() == change.kRemoved:
                        events.append(("remove", uuid, token, token))
                    elif change.deltaType() == change.kAdded:
                        events.append(("add", uuid, token, token))
                elif kind == self.om.MFn.kKeyframeDeltaBlockAddRemove:
                    change = self.oma.MFnKeyframeDeltaBlockAddRemove(obj)
                    times = self.om.MTimeArray()
                    change.getTimes(times)
                    operation = "remove" if change.deltaType() == change.kRemoved else "add"
                    events.extend((operation, uuid, self.token(times[i]), self.token(times[i]))
                                  for i in range(times.length()))
            if not events:
                return
            marks = self.store.read()
            updated = follow_edits(marks, events, self.removed, self.key_times, self.restoring)
            if updated != marks:
                self._write(updated)
            self._last_error = None
        except Exception as exc:
            self._warning(exc)
        finally:
            self._busy = False

    def _node_removed(self, obj, *args):
        if self.suspended:
            return
        try:
            uuid = self.om.MFnDependencyNode(obj).uuid().asString()
            if uuid not in self.key_times:
                return
            marks = self.store.read()
            deleted = {k: v for k, v in marks.items() if k.startswith(uuid + "@")}
            if deleted:
                self.deleted_curves[uuid] = deleted
                self._write({k: v for k, v in marks.items() if k not in deleted})
        except Exception as exc:
            self._warning(exc)

    def _node_added(self, obj, *args):
        if self.suspended or not self.deleted_curves:
            return
        try:
            uuid = self.om.MFnDependencyNode(obj).uuid().asString()
            # Undo restores the same curve UUID; a new curve gets a fresh UUID.
            deleted = self.deleted_curves.pop(uuid, None)
            if deleted:
                marks = self.store.read()
                marks.update(deleted)
                self._write(marks)
        except Exception as exc:
            self._warning(exc)
