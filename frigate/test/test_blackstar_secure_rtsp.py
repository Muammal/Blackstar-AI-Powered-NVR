"""Black Star: cameras that only accept encrypted video (RTSP over TLS)."""

import asyncio
import datetime
import json
import os
import socket
import ssl
import subprocess as sp
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from frigate.api.camera import _use_encrypted_rtsp, ffprobe, ffprobe_snapshot
from frigate.util.services import secure_rtsp_url

SECURE = "frigate.api.camera.secure_rtsp_url"
PROBE = "frigate.api.camera.ffprobe_stream"
SNAPSHOT = "frigate.api.camera.run_ffmpeg_snapshot"


def _self_signed(folder: str) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "camera")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=9))
        .not_valid_after(now - datetime.timedelta(days=1))  # expired, like many
        .sign(key, hashes.SHA256())
    )
    path = os.path.join(folder, "camera.pem")
    with open(path, "wb") as f:
        f.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            )
        )
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    return path


class _Port:
    """Local camera port; `context` makes it speak TLS, else it hangs up."""

    def __init__(self, context: ssl.SSLContext | None) -> None:
        self.context = context
        self.received: list[bytes] = []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            try:
                if self.context:
                    client.settimeout(2)
                    with self.context.wrap_socket(client, server_side=True) as tls:
                        self.received.append(tls.recv(1000))
                else:
                    client.close()
            except OSError:
                pass


class TestSecureRtspUrl(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as folder:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(_self_signed(folder))
        cls.tls = _Port(context)
        cls.plain = _Port(None)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tls.server.close()
        cls.plain.server.close()

    def test_encrypted_port(self):
        host = f"127.0.0.1:{self.tls.port}"
        path = "/cam/realmonitor?channel=1&subtype=0"
        for login in ("", "admin:secret@", ":@", "admin:p@ss/w:o?rd#1@"):
            self.assertEqual(
                secure_rtsp_url(f"rtsp://{login}{host}{path}"),
                f"rtsps://{login}{host}{path}",
            )
        self.assertEqual(secure_rtsp_url(f"rtsp://{host}"), f"rtsps://{host}")
        # nothing is sent after the handshake, so no credentials either
        self.assertEqual(b"".join(self.tls.received), b"")

    def test_port_is_always_written(self):
        with (
            patch("frigate.util.services.socket.create_connection") as connect,
            patch("frigate.util.services.ssl.SSLContext"),
        ):
            self.assertEqual(
                secure_rtsp_url("rtsp://a:b@cam.lan/live"),
                "rtsps://a:b@cam.lan:554/live",
            )
            self.assertEqual(connect.call_args[0][0], ("cam.lan", 554))
            self.assertEqual(
                secure_rtsp_url("rtsp://[fe80::1]:5554/x"), "rtsps://[fe80::1]:5554/x"
            )
            self.assertEqual(connect.call_args[0][0], ("fe80::1", 5554))

    def test_not_encrypted_or_not_rtsp(self):
        closed = socket.create_server(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()
        for url in (
            f"rtsp://127.0.0.1:{self.plain.port}/live",
            f"rtsp://127.0.0.1:{port}/live",
            f"rtsps://127.0.0.1:{self.tls.port}/live",
            f"http://127.0.0.1:{self.tls.port}/live",
            "rtsp://127.0.0.1:99999/live",
            "rtsp://",
            "",
        ):
            self.assertIsNone(secure_rtsp_url(url), url)


def _result(ok: bool, stderr: bytes = b"") -> sp.CompletedProcess:
    return sp.CompletedProcess([], 0 if ok else 1, b'{"streams": []}', stderr)


class TestWizardProbe(unittest.TestCase):
    def setUp(self) -> None:
        camera = SimpleNamespace(
            enabled=True,
            ffmpeg=SimpleNamespace(inputs=[SimpleNamespace(path="rtsp://a:b@cam/1")]),
        )
        config = SimpleNamespace(ffmpeg=None, cameras={"door": camera})
        self.request = SimpleNamespace(app=SimpleNamespace(frigate_config=config))

    def probe(self, paths: str, results: list, secure: str | None):
        with (
            patch(PROBE, side_effect=results) as probe,
            patch(SECURE, return_value=secure) as check,
        ):
            body = json.loads(ffprobe(self.request, paths=paths).body)[0]
        return body, [c[0][1] for c in probe.call_args_list], check.called

    def test_switches_to_encrypted(self):
        body, tried, _ = self.probe(
            "rtsp://cam/1",
            [_result(False, b"Invalid data"), _result(True)],
            "rtsps://cam:554/1",
        )
        self.assertEqual(tried, ["rtsp://cam/1", "rtsps://cam:554/1"])
        self.assertEqual(body["return_code"], 0)
        self.assertEqual(body["secure_url"], "rtsps://cam:554/1")

    def test_reports_the_error_of_the_encrypted_try(self):
        body, _, _ = self.probe(
            "rtsp://cam/1",
            [_result(False, b"Invalid data"), _result(False, b"401 Unauthorized")],
            "rtsps://cam:554/1",
        )
        self.assertEqual(body["stderr"], ["401 Unauthorized"])

    def test_plain_camera_is_not_checked(self):
        body, tried, checked = self.probe("rtsp://cam/1", [_result(True)], None)
        self.assertEqual((len(tried), checked), (1, False))
        self.assertNotIn("secure_url", body)

    def test_unencrypted_failure_keeps_its_error(self):
        body, tried, _ = self.probe("rtsp://cam/1", [_result(False, b"404")], None)
        self.assertEqual((len(tried), body["stderr"]), (1, ["404"]))

    def test_unreachable_camera_is_not_checked(self):
        failed = _result(False, b"\nffprobe timed out")
        _, _, checked = self.probe("rtsp://cam/1", [failed], None)
        self.assertFalse(checked)

    def test_configured_camera_never_returns_its_login(self):
        body, _, checked = self.probe("camera:door", [_result(False, b"x")], "rtsps://")
        self.assertFalse(checked)
        self.assertNotIn("secure_url", body)

    def test_preview_picture(self):
        """Any password works, and a failure does not write it to the log."""
        url = "rtsps://admin:p@ss/w@cam:554/1"
        with patch(SNAPSHOT, return_value=(b"jpeg", "")) as snapshot:
            response = ffprobe_snapshot(self.request, url=url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(snapshot.call_args[0][1], "rtsps://admin:p%40ss%2Fw@cam:554/1")
        with (
            patch(SNAPSHOT, return_value=(None, f"cannot open {url}")),
            self.assertLogs("frigate.api.camera", "ERROR") as logs,
        ):
            response = ffprobe_snapshot(self.request, url=url)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("p@ss", "".join(logs.output))

    def test_onvif_addresses(self):
        def candidates():
            return [{"uri": f"rtsp://cam:554/{n}", "source": "x"} for n in range(2)]

        found = candidates()
        with patch(SECURE, side_effect=lambda u: u.replace("rtsp:", "rtsps:")):
            asyncio.run(_use_encrypted_rtsp(found))
        self.assertEqual(
            [c["uri"] for c in found], ["rtsps://cam:554/0", "rtsps://cam:554/1"]
        )
        found = candidates()
        with patch(SECURE, return_value=None) as check:
            asyncio.run(_use_encrypted_rtsp(found))
            asyncio.run(_use_encrypted_rtsp([{"uri": "http://cam/flv"}]))
            asyncio.run(_use_encrypted_rtsp([]))
        self.assertEqual((found, check.call_count), (candidates(), 1))


if __name__ == "__main__":
    unittest.main()
