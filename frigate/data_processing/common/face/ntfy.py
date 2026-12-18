"""Black Star: build ntfy push notifications for unauthorized-person alerts.

ntfy (https://ntfy.sh) delivers instant phone notifications. One HTTP PUT
carries everything: the body is the face photo (shown as an attachment) and
headers set the title, message text, priority, emoji tag and tap-through link.

Header values must be latin-1 for HTTP libraries, so any text that is not
plain ASCII (e.g. Arabic names) is sent RFC 2047 encoded, which ntfy decodes.
"""

import base64
import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)


def encode_header(value: str) -> str:
    """ASCII text as is; anything else as an RFC 2047 UTF-8 encoded word."""
    try:
        value.encode("ascii")
        return value
    except UnicodeEncodeError:
        return (
            "=?UTF-8?B?"
            + base64.b64encode(value.encode("utf-8")).decode("ascii")
            + "?="
        )


def alert_text(payload: dict[str, Any], camera_name: str) -> tuple[str, str]:
    """(title, message) for an unauthorized_person alert payload."""
    reason = payload.get("reason", "unknown")
    name = payload.get("name") or ""
    when = time.strftime(
        "%H:%M:%S", time.localtime(payload.get("timestamp", time.time()))
    )
    cameras = payload.get("incident_cameras") or []

    if reason == "expired":
        title = f"Access expired: {name} at {camera_name}"
        message = f"{name} was recognized at {when}, but their access period has ended."
    elif reason == "spoof":
        title = f"Possible photo or screen: {name} at {camera_name}"
        message = (
            f"A face matching {name} was seen at {when}, but it looks like a photo "
            "or a phone/tablet screen rather than a real person. Check the camera."
        )
    elif reason == "not_yet_valid":
        title = f"Access not yet valid: {name} at {camera_name}"
        message = f"{name} was recognized at {when}, before their access period starts."
    else:
        title = f"Unauthorized person at {camera_name}"
        message = (
            f"Face seen {payload.get('unknown_faces', 0)} times at {when} "
            "without matching anyone in the Face Library."
        )

    if len(cameras) > 1:
        message += f" Also seen on: {', '.join(c for c in cameras if c != payload.get('camera'))}."

    return title, message


def ntfy_headers(
    payload: dict[str, Any],
    camera_name: str,
    *,
    priority: int = 5,
    token: str | None = None,
    public_url: str | None = None,
    with_image: bool = True,
) -> dict[str, str]:
    title, message = alert_text(payload, camera_name)
    headers = {
        "Title": encode_header(title),
        "Message": encode_header(message),
        "Priority": str(priority),
        "Tags": "rotating_light",
    }

    if with_image:
        headers["Filename"] = f"unauthorized-{payload.get('camera', 'camera')}.jpg"

    if public_url and payload.get("incident_id"):
        link = f"{public_url.rstrip('/')}/security?incident={payload['incident_id']}"
        headers["Click"] = link
        headers["Actions"] = f"view, Open incident, {link}"

    if token:
        headers["Authorization"] = f"Bearer {token}"

    return headers


def send_ntfy(
    url: str,
    payload: dict[str, Any],
    camera_name: str,
    face_jpg: bytes,
    *,
    priority: int,
    token: str | None,
    public_url: str | None,
) -> None:
    """Push an alert to phones via ntfy, with the face photo when possible."""
    try:
        if face_jpg:
            response = requests.put(
                url,
                data=face_jpg,
                headers=ntfy_headers(
                    payload,
                    camera_name,
                    priority=priority,
                    token=token,
                    public_url=public_url,
                ),
                timeout=15,
            )
            if response.ok:
                return
            # self-hosted ntfy has attachments off by default: send text only
            logger.info(
                f"ntfy rejected the photo (HTTP {response.status_code}); sending text only"
            )

        headers = ntfy_headers(
            payload,
            camera_name,
            priority=priority,
            token=token,
            public_url=public_url,
            with_image=False,
        )
        response = requests.post(url, data=b"", headers=headers, timeout=15)
        if not response.ok:
            logger.warning(f"ntfy alert failed: HTTP {response.status_code}")
    except requests.RequestException as e:
        logger.warning(f"ntfy alert failed: {e}")
