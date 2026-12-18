"""Black Star: decide when a tracked person is unauthorized, and group sightings.

A tracked person is reported as unauthorized when either

* their face is captured clearly ``min_unknown_faces`` times without one
  confident match to anyone in the Face Library (reason ``unknown``), or
* they confidently match someone whose access period is not active
  (reason ``expired`` or ``not_yet_valid``).

People whose face is never captured are never reported, which keeps
backs-of-heads and distant passers-by from raising alarms.

Sightings on any camera are grouped into incidents: a newly reported person
joins a recent incident when their face looks like that incident's faces
(or, for named people, when the name matches), so one intruder walking
through the building produces one incident.

Nothing here does I/O, so the logic can be unit tested on its own.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

REASON_UNKNOWN = "unknown"
REASON_EXPIRED = "expired"  # same values as access.ACCESS_*
REASON_NOT_YET_VALID = "not_yet_valid"
REASON_SPOOF = "spoof"  # recognized, but the face looks like a photo or screen


def unauthorized_label(reason: str, name: str | None, unknown_label: str) -> str:
    """Sub label shown on the person, e.g. 'Unauthorized' or 'Jane (access expired)'."""
    if reason == REASON_EXPIRED and name:
        return f"{name} (access expired)"
    if reason == REASON_NOT_YET_VALID and name:
        return f"{name} (not yet valid)"
    if reason == REASON_SPOOF and name:
        return f"{name} (possible photo or screen)"
    return unknown_label


def is_unauthorized_label(text: str | None, unknown_label: str) -> bool:
    if not text:
        return False
    return (
        text == unknown_label
        or text.endswith(" (access expired)")
        or text.endswith(" (not yet valid)")
        or text.endswith(" (possible photo or screen)")
    )


class AlertAction(str, Enum):
    none = "none"  # nothing to do
    alert = "alert"  # newly unauthorized: label, notify and start tracking
    suppressed = "suppressed"  # newly unauthorized inside the cooldown: no notification


@dataclass
class Decision:
    action: AlertAction
    reason: str | None = None
    name: str | None = None


NO_DECISION = Decision(AlertAction.none)


@dataclass
class PersonState:
    camera: str
    unknown_faces: int = 0
    recognized: bool = False
    reported: bool = False
    reason: str | None = None
    name: str | None = None
    incident_id: str | None = None
    last_snapshot: float | None = None


class UnauthorizedTracker:
    """Per tracked-object state for unauthorized person alerts."""

    def __init__(self) -> None:
        self._people: dict[str, PersonState] = {}
        self._last_alert: dict[str, float] = {}

    def record_face(
        self,
        object_id: str,
        camera: str,
        name: str | None,
        score: float,
        now: float,
        *,
        access_reason: str | None,
        recognition_threshold: float,
        min_unknown_faces: int,
        cooldown: float,
    ) -> Decision:
        """Record one face capture and decide whether to report the person now.

        ``access_reason`` is the access status of ``name`` (None = authorized);
        it only matters when the match is confident.
        """
        state = self._people.setdefault(object_id, PersonState(camera=camera))
        confident = bool(name) and name != "unknown" and score >= recognition_threshold

        if confident and access_reason is None:
            # a confident match to an authorized person settles it
            state.recognized = True
            return NO_DECISION

        # a liveness verdict can arrive after the person was already shown as recognized
        spoof = confident and access_reason == REASON_SPOOF
        if (state.recognized and not spoof) or state.reported:
            if not confident:
                state.unknown_faces += 1
            return NO_DECISION

        if confident:
            reason, matched = access_reason, name
        else:
            state.unknown_faces += 1
            if state.unknown_faces < min_unknown_faces:
                return NO_DECISION
            reason, matched = REASON_UNKNOWN, None

        # each tracked person is reported once, whether notified or suppressed
        state.reported = True
        state.reason = reason
        state.name = matched

        last = self._last_alert.get(camera)
        if last is not None and now - last < cooldown:
            return Decision(AlertAction.suppressed, reason, matched)

        self._last_alert[camera] = now
        return Decision(AlertAction.alert, reason, matched)

    def is_flagged(self, object_id: str) -> bool:
        """True while this person is reported unauthorized and not since recognized."""
        state = self._people.get(object_id)
        return bool(state and state.reported and not state.recognized)

    def state(self, object_id: str) -> PersonState | None:
        return self._people.get(object_id)

    def set_incident(self, object_id: str, incident_id: str) -> None:
        if object_id in self._people:
            self._people[object_id].incident_id = incident_id

    def snapshot_due(self, object_id: str, now: float, interval: float) -> bool:
        """True when a tracking photo of this flagged person should be taken now."""
        if interval <= 0 or not self.is_flagged(object_id):
            return False

        state = self._people[object_id]
        if state.last_snapshot is not None and now - state.last_snapshot < interval:
            return False

        state.last_snapshot = now
        return True

    def forget(self, object_id: str) -> None:
        self._people.pop(object_id, None)


@dataclass
class _Incident:
    id: str
    last_seen: float
    name: str | None = None
    embeddings: list[np.ndarray] = field(default_factory=list)


class IncidentLinker:
    """Groups unauthorized sightings across cameras into incidents."""

    MAX_EMBEDDINGS = 8

    def __init__(self) -> None:
        self._incidents: list[_Incident] = []

    def assign(
        self,
        now: float,
        *,
        window: float,
        name: str | None = None,
        embedding: np.ndarray | None = None,
        similarity: Callable[[np.ndarray, np.ndarray], float] | None = None,
        threshold: float = 0.8,
    ) -> tuple[str, bool]:
        """Return (incident_id, is_new) for a newly reported person."""
        self._incidents = [i for i in self._incidents if now - i.last_seen <= window]

        match: _Incident | None = None

        if name:
            match = next((i for i in self._incidents if i.name == name), None)
        elif embedding is not None and similarity is not None:
            best = 0.0
            for incident in self._incidents:
                if incident.name or not incident.embeddings:
                    continue
                score = max(similarity(embedding, e) for e in incident.embeddings)
                if score >= threshold and score > best:
                    best, match = score, incident

        if match is None:
            match = _Incident(
                id=f"{now:.0f}-{secrets.token_hex(3)}", last_seen=now, name=name
            )
            self._incidents.append(match)
            is_new = True
        else:
            match.last_seen = now
            is_new = False

        if embedding is not None and not name:
            match.embeddings.append(embedding)
            del match.embeddings[: -self.MAX_EMBEDDINGS]

        return match.id, is_new

    def touch(self, incident_id: str, now: float) -> None:
        for incident in self._incidents:
            if incident.id == incident_id:
                incident.last_seen = now
                return
