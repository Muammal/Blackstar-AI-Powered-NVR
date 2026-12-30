"""Black Star: audit log."""

import os
import time
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from frigate import blackstar_audit as audit
from frigate.api.auth import hash_password, limiter
from frigate.models import AuditLog, Event, Recordings, ReviewSegment, User
from frigate.test.http_api.base_http_test import BaseTestHttp

PASSWORD = "a-valid-password-123"
ADMIN = {"remote-user": "admin", "remote-role": "admin"}
GUARD = {"remote-user": "guard1", "remote-role": "viewer"}


class AuditTestCase(BaseTestHttp):
    def setUp(self):
        super().setUp([AuditLog, Event, Recordings, ReviewSegment, User])
        audit._views.clear()
        audit._last_prune = 0.0
        self.minimal_config["auth"] = {"roles": {"lobby": ["front_door"]}}
        self.app = super().create_app()
        self.app.config_publisher = MagicMock()
        User.insert(
            username="guard1",
            role="viewer",
            password_hash=hash_password(PASSWORD, iterations=1),
            notification_tokens=[],
        ).execute()
        self.addCleanup(setattr, limiter, "enabled", limiter.enabled)
        limiter.enabled = False
        self.client = TestClient(self.app, follow_redirects=False)

    def entries(self):
        return [
            (e.user, e.action, e.target, e.detail, e.result)
            for e in AuditLog.select().order_by(AuditLog.id)
        ]


class TestSessions(AuditTestCase):
    def test_login_and_logout(self):
        res = self.client.post(
            "/login",
            json={"user": "guard1", "password": PASSWORD},
            # nginx does not strip this on the login route
            headers={"remote-user": "admin", "x-forwarded-for": "10.0.0.7"},
        )
        self.assertEqual(res.status_code, 200)
        self.client.get("/logout", headers={"remote-user": "admin"})

        self.assertEqual(
            self.entries(),
            [
                ("guard1", "session.login", "", {}, "ok"),
                ("guard1", "session.logout", "", {}, "ok"),
            ],
        )
        first = AuditLog.select().order_by(AuditLog.id).get()
        self.assertEqual((first.ip, first.role), ("10.0.0.7", "viewer"))

    def test_logout_without_a_valid_session_is_not_stored(self):
        cookie = self.app.frigate_config.auth.cookie_name
        self.client.get("/logout")
        self.client.get("/logout", headers={"cookie": f"{cookie}=forged"})
        self.assertEqual(self.entries(), [])

    def test_failed_logins(self):
        self.client.post("/login", json={"user": "guard1", "password": "wrong"})
        # a password typed into the user name field must not end up in the log
        self.client.post("/login", json={"user": PASSWORD, "password": "x"})
        self.assertEqual(
            self.entries(),
            [
                ("guard1", "session.login", "", {}, "denied"),
                ("", "session.login", "", {}, "denied"),
            ],
        )
        self.assertNotIn(PASSWORD, str(list(AuditLog.select().dicts())))

    def test_rate_limited_logins_do_not_flood_the_log(self):
        limiter.enabled = True
        limiter.reset()
        self.addCleanup(limiter.reset)
        from frigate.api.auth import rateLimiter

        self.addCleanup(rateLimiter.set_limit, rateLimiter.get_limit())
        rateLimiter.set_limit("2/minute")
        codes = [
            self.client.post(
                "/login", json={"user": "guard1", "password": "wrong"}
            ).status_code
            for _ in range(10)
        ]
        self.assertEqual(codes, [401] * 2 + [429] * 8)
        self.assertEqual(len(self.entries()), 3)

    def test_starter_configuration_login_limit(self):
        from frigate.api.auth import rateLimiter

        limiter.enabled = True
        limiter.reset()
        self.addCleanup(limiter.reset)
        self.addCleanup(rateLimiter.set_limit, rateLimiter.get_limit())
        # the rule in deploy/config/config.yml.example
        rateLimiter.set_limit("5/minute;20/hour")

        def login(password, forwarded_for):
            return self.client.post(
                "/login",
                json={"user": "guard1", "password": password},
                headers={"x-forwarded-for": forwarded_for},
            ).status_code

        self.assertEqual(
            [login("wrong", "10.0.0.7") for _ in range(6)], [401] * 5 + [429]
        )
        # blocked with the right password too, and a forged first hop does not help
        self.assertEqual(login(PASSWORD, "10.0.0.7"), 429)
        self.assertEqual(login(PASSWORD, "1.2.3.4, 10.0.0.7"), 429)
        # other addresses are not affected
        self.assertEqual(login(PASSWORD, "10.0.0.8"), 200)


class TestChanges(AuditTestCase):
    def test_user_changes_never_store_passwords(self):
        body = {"username": "guard2", "password": PASSWORD, "role": "viewer"}
        self.client.post("/users", json=body, headers=ADMIN)
        self.client.put(
            "/users/guard2/password", json={"password": PASSWORD}, headers=ADMIN
        )
        self.client.put("/users/guard2/role", json={"role": "admin"}, headers=ADMIN)
        self.client.delete("/users/guard2", headers=ADMIN)
        self.assertEqual(
            self.entries(),
            [
                ("admin", "user.create", "guard2", {"role": "viewer"}, "ok"),
                ("admin", "user.password", "guard2", {}, "ok"),
                ("admin", "user.role", "guard2", {"role": "admin"}, "ok"),
                ("admin", "user.delete", "guard2", {}, "ok"),
            ],
        )
        self.assertNotIn(PASSWORD, str(list(AuditLog.select().dicts())))

    def test_refused_and_failed_changes(self):
        self.client.delete("/users/guard1", headers=GUARD)
        self.client.post("/faces/Jane/delete", json={"ids": ["a"]}, headers=ADMIN)
        self.assertEqual(
            self.entries(),
            [
                ("guard1", "user.delete", "guard1", {}, "denied"),
                # face recognition is off in this configuration
                ("admin", "face.delete", "Jane", {"count": 1}, "failed"),
            ],
        )

    def test_crashing_request_is_stored(self):
        body = {"username": "guard1", "password": PASSWORD, "role": "viewer"}
        client = TestClient(self.app, raise_server_exceptions=False)
        self.assertEqual(
            client.post("/users", json=body, headers=ADMIN).status_code, 500
        )
        self.assertEqual(
            self.entries(),
            [("admin", "user.create", "guard1", {"role": "viewer"}, "failed")],
        )

    def test_face_upload_and_access_period(self):
        self.client.post(
            "/faces/Jane/register", files={"file": ("a.jpg", b"x")}, headers=ADMIN
        )
        with patch("frigate.api.blackstar.access_store"):
            for body in (
                {"valid_from": 100, "valid_until": 200},
                {"valid_from": None, "valid_until": None},
            ):
                self.client.put("/faces/Jane/access", json=body, headers=ADMIN)
        self.assertEqual(
            self.entries(),
            [
                ("admin", "face.enroll", "Jane", {}, "failed"),
                ("admin", "face.access", "Jane", {"start": 100, "end": 200}, "ok"),
                ("admin", "face.access", "Jane", {"permanent": True}, "ok"),
            ],
        )

    def test_config_change_stores_names_not_values(self):
        _, detail = audit._describe_config(
            {}, {"config_data": {"mqtt": {"password": "hunter2", "port": 1}}}, {}
        )
        self.assertEqual(detail, {"changed": "mqtt.password, mqtt.port"})
        _, detail = audit._describe_config({}, {}, {f"k{i}": "v" for i in range(12)})
        self.assertTrue(detail["changed"].endswith("k9 (+2)"))

    def test_websocket_commands(self):
        env = {
            "HTTP_REMOTE_USER": "guard1",
            "HTTP_REMOTE_ROLE": "viewer",
            "HTTP_X_FORWARDED_FOR": "10.0.0.7",
        }
        config = self.app.frigate_config
        for topic, payload, allowed in (
            ("front_door/recordings/set", "OFF", False),
            ("front_door/zone/yard/set", "ON", True),
            ("profile/set", "night", True),
            ("restart", "", True),
            ("front_door/ptz", "MOVE_LEFT", True),
            ("onConnect", "", True),
            (None, "", True),
        ):
            audit.record_command(env, config, topic, payload, allowed)
        setting = "system.camera_set"
        self.assertEqual(
            self.entries(),
            [
                (
                    "guard1",
                    setting,
                    "front_door",
                    {"setting": "recordings", "value": "OFF"},
                    "denied",
                ),
                (
                    "guard1",
                    setting,
                    "front_door",
                    {"setting": "zone/yard", "value": "ON"},
                    "ok",
                ),
                (
                    "guard1",
                    setting,
                    "*",
                    {"setting": "profile", "value": "night"},
                    "ok",
                ),
                ("guard1", "system.restart", "", {}, "ok"),
            ],
        )
        self.assertEqual({e.ip for e in AuditLog.select()}, {"10.0.0.7"})

    def test_a_broken_log_does_not_break_the_request(self):
        with (
            patch.object(AuditLog, "insert", side_effect=RuntimeError("disk full")),
            self.assertLogs("frigate.blackstar_audit", "ERROR"),
        ):
            res = self.client.delete("/users/guard1", headers=ADMIN)
        self.assertEqual(res.status_code, 200)

    def test_every_rule_matches_a_route(self):
        # an upstream merge that renames a route would silently stop its logging
        routes = {
            (method, route.path)
            for route in self.app.routes
            for method in getattr(route, "methods", None) or ()
        }
        self.assertEqual(set(audit.RULES) - routes, set())


class TestViews(AuditTestCase):
    def media(self, url: str, user="guard1", role="viewer", **headers):
        """What nginx does before it serves a file."""
        from frigate.api.auth import create_encoded_jwt

        token = create_encoded_jwt(
            user, role, int(time.time()) + 100000, self.app.jwt_token
        )
        return self.client.get(
            "/auth",
            headers={
                "authorization": f"Bearer {token}",
                "x-original-url": url,
                "x-forwarded-for": "10.0.0.7",
                **headers,
            },
        ).status_code

    def test_playback_is_one_entry_per_camera_and_hour(self):
        base = "/vod/front_door/start/7200/end/7260"
        for file in ("index.m3u8", "seg-1.m4s", "seg-2.m4s"):
            self.assertEqual(self.media(f"{base}/{file}"), 202)
        self.media("/vod/front_door/start/7300/end/7360/index.m3u8")
        self.media("//vod/clip/front_door/start/10800.5/end/10900/index.m3u8")
        self.media("/vod/event/1700000000.1-abc/index.m3u8")
        view = "footage.view"
        self.assertEqual(
            self.entries(),
            [
                ("guard1", view, "front_door", {"start": 7200, "end": 7260}, "ok"),
                ("guard1", view, "front_door", {"start": 10800.5, "end": 10900}, "ok"),
                ("guard1", view, "1700000000.1-abc", {}, "ok"),
            ],
        )
        self.assertEqual(AuditLog.select().get().ip, "10.0.0.7")

    def test_files(self):
        for url in (
            "/clips/faces/Jane/a.webp",
            "/clips/faces/John/b.webp",
        ):
            self.assertEqual(self.media(url, "admin", "admin"), 202)
            self.assertEqual(self.media(url), 403)
        self.assertEqual(
            self.entries(),
            [
                ("admin", "face.view", "", {}, "ok"),
                ("guard1", "face.view", "", {}, "denied"),
            ],
        )
        AuditLog.delete().execute()
        for url in (
            "/recordings/2026-12-28/10/front_door/05.10.mp4",
            "/exports/front_door_x.mp4",
            "/clips/unauthorized/17-ab/face-1.webp",
            "/clips/unauthorized/17-ab/5-front_door.jpg",
            "/clips/review/thumb-front_door-1.webp",
            "/api/stats",
            "/ws",
        ):
            self.media(url)
        self.assertEqual(
            [(a, t, result) for _, a, t, _, result in self.entries()],
            [
                ("footage.view", "front_door", "ok"),
                ("footage.export_view", "front_door_x.mp4", "ok"),
                ("incident.photos", "", "ok"),
                # guards get the alert photo, not the tracking photos
                ("incident.view", "17-ab", "denied"),
            ],
        )

    def test_folder_listings(self):
        for url in (
            "/clips/faces/",
            "/clips/FACES/Jane/",
            "/clips/Unauthorized/",
            "/clips/unauthorized/17/",
        ):
            self.media(url)
        self.assertEqual(
            [(a, t) for _, a, t, _, _ in self.entries()],
            [("face.view", ""), ("incident.list", ""), ("incident.view", "17")],
        )

    def test_denied_file_is_stored_with_the_user(self):
        self.assertEqual(self.media("/clips/faces/Jane/a.webp", role="lobby"), 403)
        self.assertEqual(self.entries(), [("guard1", "face.view", "", {}, "denied")])

    def test_internal_requests_are_not_people(self):
        url = "/vod/front_door/start/7200/end/7260/index.m3u8"
        port = str(self.app.auth_internal_port)
        self.assertEqual(self.media(url, **{"x-server-port": port}), 202)
        self.assertEqual(self.entries(), [])

    def test_incident_page(self):
        incident = {"id": "17-ab"}
        with patch("frigate.api.blackstar.incident_store") as store:
            store.list.return_value = [incident]
            store.get.side_effect = lambda i: incident if i == "17-ab" else None
            for _ in range(3):  # the page refreshes itself
                self.client.get("/unauthorized/incidents", headers=ADMIN)
            self.client.get("/unauthorized/incidents/17-ab", headers=ADMIN)
            self.client.get("/unauthorized/incidents/gone", headers=ADMIN)
        # photos the page loads
        self.media("/clips/unauthorized/17-ab/face.webp", "admin", "admin")
        self.media("/clips/unauthorized/17-ab/5-front_door.jpg", "admin", "admin")
        self.assertEqual(
            self.entries(),
            [
                ("admin", "incident.list", "", {}, "ok"),
                ("admin", "incident.view", "17-ab", {}, "ok"),
            ],
        )

    def test_view_is_stored_again_after_a_break_or_an_hour(self):
        with patch.object(audit.time, "time") as clock:
            stored = []
            for clock.return_value in (
                *(1_000_000 + i * 300 for i in range(14)),  # 65 minutes without a break
                1_000_000 + 13 * 300 + 601,
            ):
                stored.append(not audit._is_repeat(("admin", "incident.list")))
        self.assertEqual([i for i, s in enumerate(stored) if s], [0, 12, 14])


class TestReading(AuditTestCase):
    def setUp(self):
        super().setUp()
        for i in range(5):
            AuditLog.insert(
                timestamp=1000.0 + i,
                user="admin" if i % 2 else "guard1",
                role="admin",
                ip="10.0.0.7",
                action="face.delete" if i % 2 else "footage.view",
                target="=HYPERLINK(1)" if i == 1 else f"سارة {i}",
                detail={"count": i, "start": 1000.0},
                result="ok",
            ).execute()
        self.client.headers.update(ADMIN)
        audit._last_prune = time.time()  # the entries above are from 1970

    def get(self, **params):
        body = self.client.get("/audit", params=params).json()
        return [e["timestamp"] - 1000 for e in body["entries"]], body["next"]

    def test_pages(self):
        first, cursor = self.get(limit=2, before=2000)
        second, cursor = self.get(limit=2, before=2000, before_id=cursor)
        third, end = self.get(limit=2, before=2000, before_id=cursor)
        self.assertEqual((first, second, third, end), ([4, 3], [2, 1], [0], None))

    def test_filters(self):
        self.assertEqual(self.get(user="guard1", before=2000)[0], [4, 2, 0])
        self.assertEqual(self.get(category="face", before=2000)[0], [3, 1])
        self.assertEqual(self.get(after=1001, before=1003)[0], [2, 1])
        self.assertEqual(self.get(result="denied")[0], [])
        res = self.client.get("/audit/filters").json()
        self.assertEqual(res["users"], ["admin", "guard1"])
        self.assertIn("incident", res["categories"])

    def test_csv(self):
        res = self.client.get("/audit/export", params={"category": "face"})
        lines = res.content.decode("utf-8-sig").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("سارة 3", lines[1])
        self.assertIn("count=3; start=1970-01-01", lines[1])
        self.assertIn(",'=HYPERLINK(1),", lines[2])

    def test_only_admins_read_it_and_reading_is_stored(self):
        for path in ("/audit", "/audit/export", "/audit/filters"):
            res = self.client.get(path, headers=GUARD)
            self.assertEqual(res.status_code, 403, path)
        self.client.get("/audit")
        self.client.get("/audit", params={"user": "guard1"})
        self.client.get("/audit/export")
        self.assertEqual(
            [(u, a, r) for u, a, _, _, r in self.entries()[5:]],
            [
                ("guard1", "audit.view", "denied"),
                ("guard1", "audit.export", "denied"),
                ("admin", "audit.view", "ok"),
                ("admin", "audit.export", "ok"),
            ],
        )

    def test_there_is_no_way_to_change_it(self):
        methods = {
            m
            for r in self.app.routes
            if getattr(r, "path", "").startswith("/audit")
            for m in r.methods
        }
        self.assertEqual(methods, {"GET"})


class TestRetention(AuditTestCase):
    def test_old_entries_are_removed(self):
        for days, env, kept in (
            (364, "", 2),
            (366, "", 1),
            (366, "0", 2),
            (31, "30", 1),
        ):
            with self.subTest(days=days, env=env):
                AuditLog.delete().execute()
                audit._last_prune = 0.0
                with (
                    patch.dict(os.environ, {"BLACKSTAR_AUDIT_DAYS": env}),
                    patch.object(audit.time, "time", return_value=1e9 - days * 86400),
                ):
                    audit._last_prune = 2e9
                    audit.record(user="a", action="session.login")
                audit._last_prune = 0.0
                with (
                    patch.dict(os.environ, {"BLACKSTAR_AUDIT_DAYS": env}),
                    patch.object(audit.time, "time", return_value=1e9),
                ):
                    audit.record(user="b", action="session.login")
                self.assertEqual(AuditLog.select().count(), kept)

    def test_bad_setting_uses_the_default(self):
        for bad in ("abc", "-5", "nan"):
            with patch.dict(os.environ, {"BLACKSTAR_AUDIT_DAYS": bad}):
                self.assertEqual(audit.retain_days(), 365)
