"""Black Star: handling incidents, and who may see them."""

import json
import os
import tempfile
import time
from unittest.mock import patch

from frigate.data_processing.common.face import incidents
from frigate.data_processing.common.face.incidents import IncidentStore
from frigate.models import AuditLog, Event, Recordings, ReviewSegment, User
from frigate.test.http_api.base_http_test import AuthTestClient, BaseTestHttp

ADMIN = {"remote-user": "boss", "remote-role": "admin"}
VIEWER = {"remote-user": "sara", "remote-role": "viewer"}
LOBBY = {"remote-user": "ali", "remote-role": "lobby"}  # front_door only
UNKNOWN_ROLE = {"remote-user": "eve", "remote-role": "gone"}

BOTH, YARD = "100-both", "200-yard"  # YARD was only seen on back_door


def fill(store: IncidentStore, now: float) -> None:
    """Two incidents: one on both cameras, a later one on back_door only."""
    seen = [(BOTH, "front_door"), (BOTH, "back_door"), (YARD, "back_door")]
    for number, (incident_id, camera) in enumerate(seen):
        event = f"event-{number}"
        face = f"face-{event}.webp"
        open(store.image_path(incident_id, face), "wb").close()
        store.record_detection(
            incident_id,
            is_new=number != 1,
            now=now + number,
            camera=camera,
            event_id=event,
            reason="unknown",
            name=None,
            face_file=face,
        )
        store.add_sighting(
            incident_id,
            now=now + number,
            camera=camera,
            event_id=event,
            file_name=f"{number}-{camera}.jpg",
        )


class TestIncidentHandling(BaseTestHttp):
    def setUp(self):
        super().setUp([AuditLog, Event, Recordings, ReviewSegment, User])
        self.minimal_config["auth"] = {"roles": {"lobby": ["front_door"]}}
        cameras = self.minimal_config["cameras"]
        cameras["back_door"] = cameras["front_door"]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = IncidentStore(folder.name)
        self.now = time.time()
        fill(self.store, self.now)
        store_patch = patch("frigate.api.blackstar.incident_store", self.store)
        store_patch.start()
        self.addCleanup(store_patch.stop)
        self.client = AuthTestClient(super().create_app())

    def ids(self, headers, query=""):
        res = self.client.get(f"/unauthorized/incidents{query}", headers=headers)
        self.assertEqual(res.status_code, 200)
        return [i["id"] for i in res.json()]

    def status(self, headers, status, incident=BOTH, **extra):
        return self.client.put(
            f"/unauthorized/incidents/{incident}/status",
            json={"status": status, **extra},
            headers=headers,
        )

    def test_who_sees_what(self):
        self.assertEqual(self.ids(ADMIN), [YARD, BOTH])
        self.assertEqual(self.ids(VIEWER), [YARD, BOTH])
        self.assertEqual(self.ids(LOBBY), [BOTH])
        self.assertEqual(self.ids(UNKNOWN_ROLE), [])

        # nothing about the other camera reaches the lobby guard
        res = self.client.get(f"/unauthorized/incidents/{BOTH}", headers=LOBBY)
        self.assertNotIn("back_door", res.text)
        self.assertNotIn("event-1", res.text)
        self.assertEqual(res.json()["events"], ["event-0"])
        self.assertEqual(res.json()["face"], "face-event-0.webp")

    def test_incidents_of_other_cameras_are_refused(self):
        base = f"/unauthorized/incidents/{YARD}"
        for headers in (LOBBY, UNKNOWN_ROLE):
            codes = [
                self.client.get(base, headers=headers).status_code,
                self.status(headers, "in_progress", YARD).status_code,
                self.client.post(
                    f"{base}/notes", json={"text": "x"}, headers=headers
                ).status_code,
                self.client.put(
                    f"{base}/keep", json={"keep": True}, headers=headers
                ).status_code,
                self.client.delete(base, headers=headers).status_code,
            ]
            self.assertEqual(codes, [403] * 5, headers)
        self.assertEqual(self.store.get(YARD)["handling"]["log"], [])

    def test_not_logged_in(self):
        for role in ("viewer", ""):
            headers = {"remote-user": "anonymous", "remote-role": role}
            res = self.client.get("/unauthorized/incidents", headers=headers)
            self.assertEqual(res.status_code, 401, headers)

    def test_take_close_and_reopen(self):
        handling = self.status(LOBBY, "in_progress").json()["handling"]
        self.assertEqual((handling["status"], handling["user"]), ("in_progress", "ali"))

        # closing needs an outcome, and only closing takes one
        self.assertEqual(self.status(LOBBY, "handled").status_code, 400)
        self.assertEqual(self.status(LOBBY, "new", outcome="mistake").status_code, 400)
        self.assertEqual(self.status(LOBBY, "done").status_code, 422)

        res = self.status(VIEWER, "handled", outcome="authorized", note=" New guard ")
        handling = res.json()["handling"]
        self.assertEqual(
            (handling["status"], handling["outcome"], handling["user"]),
            ("handled", "authorized", "sara"),
        )
        self.assertEqual(handling["log"][-1]["text"], "New guard")

        handling = self.status(ADMIN, "in_progress").json()["handling"]
        self.assertIsNone(handling["outcome"])
        self.assertEqual([e["user"] for e in handling["log"]], ["ali", "sara", "boss"])

    def test_views(self):
        self.status(ADMIN, "handled", outcome="confirmed")
        self.store.set_keep(YARD, user="boss", keep=True)
        self.assertEqual(self.ids(ADMIN, "?view=open"), [YARD])
        self.assertEqual(self.ids(ADMIN, "?view=handled"), [BOTH])
        self.assertEqual(self.ids(ADMIN, "?view=kept"), [YARD])
        # the limit counts what the user can see
        self.assertEqual(self.ids(LOBBY, "?limit=1"), [BOTH])

    def test_seen_again_after_closing(self):
        self.status(ADMIN, "handled", outcome="confirmed")
        for later, seen_again in ((60, False), (3600, True)):
            self.store.add_sighting(
                BOTH,
                now=self.now + later,
                camera="front_door",
                event_id="event-0",
                file_name=f"{later}.jpg",
            )
            handling = self.store.get(BOTH)["handling"]
            self.assertEqual(handling["seen_again"], seen_again)
        self.assertIn(BOTH, self.ids(ADMIN, "?view=open"))
        # new photos did not touch the handling
        self.assertEqual(handling["outcome"], "confirmed")

    def test_notes(self):
        url = f"/unauthorized/incidents/{BOTH}/notes"
        for text in ("", "   ", "x" * 2001):
            res = self.client.post(url, json={"text": text}, headers=LOBBY)
            self.assertEqual(res.status_code, 422)
        self.client.post(url, json={"text": "تم التحقق منه"}, headers=LOBBY)
        res = self.client.post(url, json={"text": "Left at 9"}, headers=VIEWER)
        log = res.json()["handling"]["log"]
        self.assertEqual(
            [(e["user"], e["text"]) for e in log],
            [("ali", "تم التحقق منه"), ("sara", "Left at 9")],
        )
        self.assertEqual(res.json()["handling"]["status"], "new")

        with patch.object(incidents, "MAX_LOG", 2):
            res = self.client.post(url, json={"text": "more"}, headers=LOBBY)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(len(self.store.get(BOTH)["handling"]["log"]), 2)

    def test_keep(self):
        url = f"/unauthorized/incidents/{BOTH}"

        def keep(headers, value):
            return self.client.put(
                f"{url}/keep", json={"keep": value}, headers=headers
            ).status_code

        self.assertEqual(keep(LOBBY, True), 200)
        self.assertEqual(keep(VIEWER, True), 200)  # no second entry
        self.assertEqual(len(self.store.get(BOTH)["handling"]["log"]), 1)

        # neither the retention period nor an admin removes it by accident
        later = self.now + 100 * 86400
        self.assertEqual(self.store.cleanup(retain_days=14, now=later), 1)
        self.assertEqual(self.ids(ADMIN), [BOTH])
        self.assertEqual(self.client.delete(url, headers=ADMIN).status_code, 409)

        self.assertEqual(keep(LOBBY, False), 403)
        self.assertEqual(self.client.delete(url, headers=LOBBY).status_code, 403)
        self.assertEqual(keep(ADMIN, False), 200)
        self.assertEqual(self.client.delete(url, headers=ADMIN).status_code, 200)
        self.assertEqual(self.client.get(url, headers=ADMIN).status_code, 404)

    def test_damaged_handling_file_is_not_deleted_or_overwritten(self):
        path = os.path.join(self.store.base_dir, BOTH, "handling.json")
        with open(path, "w") as f:
            f.write("{")
        with self.assertLogs(incidents.logger, "ERROR"):
            self.store.cleanup(retain_days=1, now=self.now + 100 * 86400)
            self.assertEqual(self.ids(ADMIN), [BOTH])
        with self.assertRaises(ValueError):
            self.store.add_note(BOTH, user="boss", text="x")

    def test_incident_from_before_handling(self):
        folder = os.path.join(self.store.base_dir, BOTH)
        with open(os.path.join(folder, "incident.json")) as f:
            incident = json.load(f)
        del incident["event_cameras"], incident["faces"]
        with open(os.path.join(folder, "incident.json"), "w") as f:
            json.dump(incident, f)
        res = self.client.get(f"/unauthorized/incidents/{BOTH}", headers=LOBBY)
        self.assertEqual(res.json()["events"], ["event-0"])  # from its photo
        self.assertIsNone(res.json()["face"])  # camera unknown: not shown
        self.assertEqual(res.json()["handling"]["status"], "new")

    def test_audit_log(self):
        self.status(LOBBY, "handled", outcome="mistake", note="secret words")
        url = f"/unauthorized/incidents/{BOTH}"
        self.client.post(f"{url}/notes", json={"text": "secret"}, headers=LOBBY)
        self.client.put(f"{url}/keep", json={"keep": True}, headers=LOBBY)
        self.client.put(f"{url}/keep", json={"keep": False}, headers=LOBBY)
        entries = [
            (e.user, e.action, e.target, e.detail, e.result)
            for e in AuditLog.select().order_by(AuditLog.id)
        ]
        status = {"status": "handled", "outcome": "mistake"}
        self.assertEqual(
            entries,
            [
                ("ali", "incident.status", BOTH, status, "ok"),
                ("ali", "incident.note", BOTH, {}, "ok"),
                ("ali", "incident.keep", BOTH, {"value": True}, "ok"),
                ("ali", "incident.keep", BOTH, {"value": False}, "denied"),
            ],
        )
