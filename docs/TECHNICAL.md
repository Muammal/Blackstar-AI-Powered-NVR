# Technical documentation

How Black Star NVR is built: the technology stack, the processes inside the server, every
function and where its code is, the data it stores, and its interfaces. It is written for
developers, integrators and IT staff. For installation, sizing and daily use, see the
[README](../README.md).

It describes version 0.18.3, which is based on Frigate 0.18.3. Black Star's own additions are
marked **Black Star**; everything else comes from Frigate.

**Contents:** [System at a glance](#system-at-a-glance) · [Technology stack](#technology-stack) ·
[Runtime architecture](#runtime-architecture) · [Video pipeline](#video-pipeline) ·
[Face recognition pipeline](#face-recognition-pipeline) · [Functions](#functions) ·
[Data storage](#data-storage) · [Access control internals](#access-control-internals) ·
[Interfaces](#interfaces) · [HTTP API reference](#http-api-reference) ·
[Configuration structure](#configuration-structure) · [Build, test and release](#build-test-and-release) ·
[Source code map](#source-code-map) · [Technical limits](#technical-limits)

---

## System at a glance

```
 Browser ──HTTPS 8971──▶ nginx ──┬──▶ web app (static files)
                                 ├──▶ FastAPI           127.0.0.1:5001   /api/...
                                 ├──▶ WebSocket server  127.0.0.1:5002   /ws
                                 ├──▶ go2rtc            127.0.0.1:1984   live view
                                 └──▶ recordings, clips, exports (files on disk)

 IP cameras ──RTSP──▶ go2rtc ──▶ FFmpeg ──▶ detection ──▶ tracking ──▶ review, events
                                     │                        │
                                     ▼                        ▼
                                 recordings            face recognition ──▶ access check
                                                                               │
                         web alert · browser push · ntfy · webhook · MQTT ◀────┘
```

A site runs up to four containers, defined in `deploy/docker-compose.yml`:

| Container | Purpose | Ports on the server |
|---|---|---|
| `blackstar-nvr` | The NVR: web app, API, video, AI, database | 8971 (HTTPS), 8554 (RTSP), 8555 TCP+UDP (WebRTC) |
| `blackstar-watchdog` | **Black Star.** Health alerts. Same image, separate process, read-only access | none |
| `ntfy` | Private push server for guards' phones | 8080 |
| `ollama` | Optional. Local vision language models (Compose profile `vlm`) | none |

---

## Technology stack

### Front end

A single-page web app in `web/`. Exact versions are locked in `web/package-lock.json`.

| Job | Technology | Version |
|---|---|---|
| Framework | React | 19.2 |
| Language | TypeScript | 5.9 |
| Build tool | Vite | 6.4 |
| Styling | Tailwind CSS | 3.4 |
| Interface components | Radix UI | per component |
| Server data and caching | SWR, Axios | 2.4, 1.13 |
| Page routing | React Router | 6.30 |
| Forms and validation | React Hook Form, Zod | 7.72, 3.23 |
| Settings forms, generated from the server's schema | react-jsonschema-form | 6.4 |
| Configuration editor | Monaco with monaco-yaml | 0.52, 5.4 |
| Languages (English and Arabic) | i18next | 24.2 |
| Recorded video | hls.js | 1.6 |
| Charts | ApexCharts | 3.52 |
| Drawing zones and masks | Konva (react-konva) | 19.2 |
| Built-in documentation | react-markdown | 9.1 |
| Unit tests | Vitest | 3.0 |
| Code checks | ESLint, Prettier | 8.57, 3.3 |

### Back end

Python 3.11 in `frigate/`. Versions are pinned in `docker/main/requirements-wheels.txt`.

| Job | Technology | Version |
|---|---|---|
| Web framework | FastAPI, on Starlette | 0.116, 0.47 |
| Application server | Uvicorn | 0.35 |
| Validation and settings | Pydantic | 2.10 |
| Database | SQLite, through Peewee and peewee_migrate | 3.17, 1.14 |
| Vector search | sqlite-vec | in the image |
| Login tokens | joserfc (JWT) | 1.2 |
| Request limits | SlowAPI | 0.1 |
| Live updates to the browser | ws4py (WebSocket) | 0.5 |
| Messages between processes | ZeroMQ (pyzmq) | 26.2 |
| MQTT | paho-mqtt | 2.1 |
| Browser push | pywebpush, py-vapid | 2.0, 1.9 |
| Camera discovery and PTZ | onvif-zeep-async | 4.0 |
| Object tracking | Norfair | 2.3 |
| Monitoring data | prometheus-client | 0.21 |

### Artificial intelligence

| Job | Technology | Version |
|---|---|---|
| Running models on NVIDIA GPUs | ONNX Runtime GPU | 1.24 |
| Running models on CPU or Intel GPU | OpenVINO | 2025.4 |
| Image processing | OpenCV, NumPy, SciPy | 4.11, 1.26, 1.16 |
| Search embeddings | Transformers (Jina CLIP models) | 4.45 |
| Training custom classifiers | TensorFlow | 2.19 |
| Speech to text | sherpa-onnx, faster-whisper | 1.12, 1.1 |
| Vision language models | Ollama, llama.cpp, OpenAI, Azure OpenAI, Gemini | client libraries |

Models:

| Model | Used for | Where it comes from |
|---|---|---|
| SSDLite MobileNet v2 | Object detection in the starter configuration | In the image |
| YuNet | Finding faces and five landmarks | Downloaded once |
| AuraFace, ArcFace, SFace, FaceNet or a custom ONNX file | Turning a face into a numeric fingerprint | Downloaded once |
| MiniFASNet (two models) | Liveness check | In the image |
| Qwen3-VL or another vision language model | Descriptions and Chat, optional | Downloaded by `deploy/setup-vlm.sh` |

The face models have **different licences**, and ArcFace may not be used commercially without a
licence from InsightFace. See [Choosing a face model](../README.md#choosing-a-face-model).

### Platform services

| Component | Version | Job |
|---|---|---|
| Debian Linux | in the base image | Operating system of the container |
| s6-overlay | in the base image | Starts and supervises the services in the container |
| nginx | in the base image | HTTPS, login check on every request, static files, HLS video |
| go2rtc | 1.9.14 | One connection per camera stream, WebRTC, MSE, RTSP restream |
| FFmpeg | 8.0 by default; 7.0 and 5.0 included | Decoding, recording, exports |
| Docker with Compose | on the server | Deployment |
| ntfy | 2.38.3 | Phone notifications |

---

## Runtime architecture

### Services in the NVR container

s6-overlay starts these services and writes their logs to `/dev/shm/logs`:

| Service | Job |
|---|---|
| `nginx` | The only entry point for browsers |
| `go2rtc` | Camera connections and live view |
| `go2rtc-healthcheck` | Restarts go2rtc when it stops answering |
| `frigate` | The Python application described below |
| `certsync` | Reloads nginx when the TLS certificate changes |

### Processes of the Python application

`frigate/app.py` starts everything. Heavy work runs in separate processes, so one slow camera or
model does not hold up the rest.

| Process | Count | Job | Code |
|---|---|---|---|
| Main | 1 | API, tracked objects, events, storage clean-up, MQTT and WebSocket | `frigate/app.py` |
| `frigate.capture:<camera>` | one per camera | Reads decoded frames from FFmpeg into shared memory | `frigate/video/ffmpeg.py` |
| `frigate.process:<camera>` | one per camera | Motion detection, detection requests, tracking | `frigate/video/detect.py` |
| Detector | one per configured detector | Runs the object detection model | `frigate/object_detection/base.py` |
| `frigate.recording_manager` | 1 | Moves recording segments from memory to disk | `frigate/record/` |
| `frigate.review_segment_manager` | 1 | Groups activity into alerts and detections | `frigate/review/` |
| `frigate.embeddings_manager` | 1 | Faces, licence plates, classification, search, AI descriptions | `frigate/embeddings/` |
| `frigate.output` | 1 | Birdseye view, low-bandwidth live view, previews | `frigate/output/` |
| `frigate.audio_manager` | 1 | Audio events, only when a camera uses them | `frigate/events/audio.py` |

### How they communicate

- **Shared memory** (`/dev/shm`) carries the decoded frames, so they are not copied between
  processes. The size is `BLACKSTAR_SHM_SIZE`; too little causes a "Bus error".
- **ZeroMQ** over local sockets in `/tmp/cache` carries messages, settings changes and requests.
- **The dispatcher** (`frigate/comms/dispatcher.py`) passes events to the WebSocket, MQTT and
  browser push, and receives commands from them.

---

## Video pipeline

1. **Connection.** go2rtc opens one connection per camera stream and shares it between
   recording, detection and live view.
2. **Recording.** FFmpeg copies the main stream, without re-encoding, into segments of about 10
   seconds in `/tmp/cache` (memory). The recording process checks each one against the retention
   rules and moves it to disk or drops it.
3. **Motion.** The lower-resolution sub-stream is decoded at about 5 frames per second. Motion
   detection picks the regions worth analysing; motion masks exclude areas such as trees.
4. **Object detection.** Those regions go to the detector, which returns object types and
   positions.
5. **Tracking.** Norfair links detections into one tracked object with a single event ID, and
   works out zones, loitering and whether the object is stationary.
6. **Review.** Activity becomes review items: *alerts* (people and cars by default) and
   *detections* (everything else).
7. **Enrichment.** Tracked objects go to the embeddings process for faces, licence plates,
   classification, search and descriptions, when those are switched on.

**Object detectors** available in the code (`frigate/detectors/plugins/`): OpenVINO, ONNX, TensorRT,
CPU, Google Coral, Hailo, MemryX, Rockchip, Synaptics, AXERA, Teflon, DeepStack and a ZeroMQ
bridge. The Black Star image is the NVIDIA build; other accelerators need another base image.
Supported model families: SSD, YOLO (generic), YOLOX, YOLO-NAS, D-FINE and RF-DETR.

---

## Face recognition pipeline

Runs in the embeddings process. The code is in `frigate/data_processing/real_time/face.py` and
`frigate/data_processing/common/face/`.

```
 tracked person ▶ find face ▶ size check ▶ align ▶ embedding ▶ compare with Face Library
                                                                       │
                                              liveness check ◀─────────┤ (if switched on)
                                                                       ▼
                                                        average over several captures
                                                                       │
                        access period valid ▶ name shown in green ◀────┤
                                                                       ▼
                            unknown, expired, not yet valid or possible photo ▶ alert
```

1. **Find the face.** YuNet looks for a face inside the person's box. Faces below
   `detection_threshold` (0.7) or `min_area` (750 px²) are ignored.
2. **Create the embedding.** The face is aligned by its landmarks and turned into a vector by the
   chosen model.
3. **Compare.** Each person in the Face Library is one average vector. With five or more photos,
   photos that do not fit the rest are left out of it. Cosine similarity is converted to a score
   from 0 to 1, calibrated for each model.
4. **Correct for blur.** Blurry faces lose up to 0.06 of their score.
5. **Average.** The scores of one tracked person are combined, and larger faces and higher scores
   count more. A name is shown from `recognition_threshold` (0.9).
6. **Liveness** (**Black Star**, off by default). Two MiniFASNet models judge whether the face is
   real or a photo or screen, averaged over `min_frames` captures.
7. **Access check** (**Black Star**). The person's access period decides whether they are
   authorized.

### Is recognition running?

**Black Star.** `FaceRealTimeProcessor.heartbeat()` runs on every loop of the embeddings process,
also when no camera delivers pictures. Every 10 seconds it reports one state, which
`GET /api/stats` returns as `face_recognition.state` while face recognition is switched on:

| State | Meaning | Alert |
|---|---|---|
| `ok` | The models and the Face Library are loaded, and the face model passed its last self-test (once a minute) | no |
| `empty` | Nobody is enrolled | no, but the daily report says so |
| `starting` | The process started less than 30 seconds ago, or has not finished starting | yes |
| `loading` | The Face Library is not loaded yet, or loading it failed and is tried again | yes |
| `no_model` | A model file is missing or could not be loaded | yes |
| `failing` | The self-test failed, or 3 faces in a row could not be processed | yes |
| `stopped` | No report for 2 minutes: the process hangs or is gone | yes |

After 2 failed self-tests in a row the process ends itself and is started again, which loads the
model afresh. The watchdog container sends the alert once a problem has lasted 3 minutes, and the
status bar of the web app shows it too.

### When an alert is raised

The rules are in `unauthorized.py`, which does no file or network access, so they can be tested
on their own.

| Reason code | Condition |
|---|---|
| `unknown` | `min_unknown_faces` (3) clear captures without a confident match |
| `expired` | Confident match, but the access period has ended |
| `not_yet_valid` | Confident match, but the access period has not started |
| `spoof` | Confident match, but the liveness check sees a photo or screen (modes `warn` and `block`) |

- Each tracked person is reported once. `cooldown` (60 seconds) limits **notifications** per
  camera; the person is still labelled and photographed.
- Someone first reported as unknown gets their name as soon as they are recognised.
- A person whose face is never captured is never reported.

### How incidents are formed

Sightings within `link_window` (30 minutes) join one incident if the faces are similar
(`unknown_score`, 0.8) or, for enrolled people, if the name is the same. Every
`snapshot_interval` (10 seconds) a tracking photo is added. Incidents, face crops and tracking
photos are deleted after `retain_days` (14); the check runs every hour and skips incidents marked to
be kept.

### How incidents are handled

An incident is `new`, `in_progress` or `handled`; closing it needs an outcome (`confirmed`,
`authorized` or `mistake`). Each change and note is added to a log with the user and the time, up to
500 entries. The API can add to the log but not change or remove entries. If the person is seen more
than 5 minutes after closing, the incident counts as open again; the stored status stays `handled`.

The recogniser writes `incident.json` and the API writes `handling.json`, because they are separate
processes. If `handling.json` cannot be read, the incident is treated as kept.

---

## Functions

"Page" is where the function is in the web app. All settings are under **Settings**.

### Live view

| Function | Details | Page |
|---|---|---|
| Camera overview | All cameras, or a camera group, with the latest detections | Live |
| Low-latency video | WebRTC or MSE through go2rtc, with a JSMPEG fallback | Live |
| AI overlay | **Black Star.** Authorized people in green with their name, unauthorized in red | Live |
| Camera groups | Own selection of cameras per group; add or remove cameras in a picker | Live |
| Birdseye | One combined picture of the cameras with activity | Live |
| Pan, tilt, zoom | ONVIF control, presets and automatic tracking on supported cameras | Live |
| Camera switches | Turn detection, recording, snapshots or audio of a camera on and off (admins) | Live |
| Two-way audio | On cameras that support it | Live |

### Recording and review

| Function | Details | Page |
|---|---|---|
| 24/7 and motion recording | Separate retention periods; original video quality | Review |
| Alerts and detections | Review items with a timeline and "reviewed" status per user | Review |
| Previews | Speeded-up low-resolution video for fast scanning | Review |
| Motion search | Finds movement in a chosen area of past footage | Review |
| Export | Clips and time-lapses, renamed and grouped into cases | Export |
| Storage protection | Deletes the oldest hour when less than one hour of space is left | automatic |

### Detection and search

| Function | Details | Page |
|---|---|---|
| Object detection | People, vehicles, animals and other object types | all |
| Zones and masks | Polygons for areas that matter and areas to ignore, loitering time, speed estimation | Settings |
| Explore | All tracked objects, filtered by camera, label, zone, time and score | Explore |
| Semantic search | Search by description or similar picture. Off by default | Explore |
| Triggers | Notify or label when an object resembles a picture or text. Needs semantic search | Settings |
| Licence plate recognition | Reads plates and matches known ones. Off by default | Explore |
| Custom classification | Train your own object or state classes, e.g. gate open or closed | Classification |
| Bird classification | Names bird species. Off by default | Explore |
| Audio events and transcription | Recognises sounds such as speech or alarms; optional speech to text | Review |

### People and access (Black Star)

| Function | Details | Page |
|---|---|---|
| Face Library | Enrol people, manage photos, see recent recognitions | Face Library |
| Guided face scan | Five poses with three photos each, checked for pose and quality | Face Library |
| Access periods | Permanent, or valid between two dates and times | Face Library |
| Choice of face model | Five options, each showing its licence and restrictions | Settings |
| Liveness check | Detects printed photos and screens; modes `off`, `monitor`, `warn`, `block` | Settings |
| Unauthorized-person alerts | See [When an alert is raised](#when-an-alert-is-raised) | Security |
| Incidents | One case per person, across cameras, with tracking photos | Security |
| Incident handling | Take on, add notes, close with an outcome, reopen, keep past the retention period | Security |

### Notifications

| Channel | Details | Set up in |
|---|---|---|
| Web app | Panel with sound (**Black Star**, for unauthorized people) | automatic |
| Browser push | Web Push with VAPID, per user and device | Settings → Notifications |
| Phone push | **Black Star.** Private ntfy server, with the face photo and a link to the incident | `ntfy_*` options |
| Webhook | **Black Star.** JSON POST with the face photo | `webhook_url` |
| MQTT | Events, review items, states and unauthorized people | `mqtt` section |

### AI assistant (optional)

Needs a vision language model. With Ollama on the same server, no picture leaves the building.
OpenAI, Azure OpenAI and Gemini are supported too, but **those send images to the provider**.

| Function | Details |
|---|---|
| Object descriptions | Describes tracked people and vehicles in words |
| Review summaries | Summarises an alert and rates how unusual it is |
| Chat | Answers questions about the footage. It can search objects, find similar ones, describe the live picture, give a recap, watch a camera for something, and switch camera functions |

### Administration

| Function | Details | Page |
|---|---|---|
| Add-camera wizard | Finds streams by ONVIF or address, tests them, saves the camera | Settings |
| Settings pages | Forms for all settings, with a YAML editor for experts | Settings |
| Profiles | Named sets of settings to switch between, e.g. day and night | Settings |
| Users and roles | Admin, viewer, and custom roles limited to certain cameras | Settings |
| Audit log | **Black Star.** Who did what and when, with CSV export | Audit log |
| System metrics | Load, detector speed, storage per camera, GPU use | System |
| Logs | NVR, go2rtc and nginx | Logs |
| Debug replay | Runs recorded footage through detection again, to tune settings | from Review or Export |
| Health alerts | **Black Star.** `blackstar-watchdog` reports outages, also of face recognition, to phones, plus a daily report | `.env` |
| Encrypted backups | **Black Star.** `deploy/backup.sh` and `deploy/restore.sh`, AES-256 | command line |
| Built-in documentation | **Black Star.** Searchable, works offline | Documentation |

---

## Data storage

### Files

| Path in the container | On the server | Contents |
|---|---|---|
| `/config/config.yml` | `config/` | All settings |
| `/config/frigate.db` | `config/` | SQLite database |
| `/config/face_access.json` | `config/` | **Black Star.** Access periods |
| `/config/.jwt_secret` | `config/` | Key that signs login sessions; keep it secret |
| `/config/model_cache/` | `config/` | Downloaded AI models |
| `/media/frigate/recordings/` | storage folder | Video, by date, hour and camera |
| `/media/frigate/clips/` | storage folder | Snapshots, thumbnails and previews |
| `/media/frigate/clips/faces/` | storage folder | Face Library photos, one folder per person; `train/` holds recent attempts |
| `/media/frigate/clips/unauthorized/` | storage folder | **Black Star.** One folder per incident: `incident.json`, `handling.json` and photos |
| `/media/frigate/exports/` | storage folder | Exported clips |
| `/tmp/cache` | memory | Recording segments before they are saved |

The storage folder is `BLACKSTAR_STORAGE` in `.env`.

### Database tables

Defined in `frigate/models.py`. The 36 scripts in `migrations/` bring an older database up to date at
start-up.

| Table | Contents |
|---|---|
| `Event` | Tracked objects: camera, label, name, times, zones, scores |
| `Timeline` | Steps in the life of an object, e.g. entered a zone |
| `ReviewSegment`, `UserReviewStatus` | Alerts and detections, and who has reviewed them |
| `Recordings`, `RecordingsToDelete` | Every video segment with its length, size and motion |
| `Previews` | Preview videos |
| `Export`, `ExportCase` | Exports and the cases that group them |
| `Regions` | Learned detection regions per camera |
| `User` | User name, role, password hash, push registrations |
| `Trigger` | Semantic search triggers |
| `AuditLog` | **Black Star.** Time, user, role, IP address, action, target, details, result |
| `vec_thumbnails`, `vec_descriptions` | Search vectors (sqlite-vec), when semantic search is on |

### How long data is kept

| Data | Default in the code | Starter configuration |
|---|---|---|
| 24/7 video | not kept | 7 days |
| Video with motion | not kept | 14 days |
| Video of alerts and detections | 10 days | 30 days |
| Incidents, face crops, tracking photos (unless the incident is kept) | 14 days | 14 days |
| Audit log | 365 days | 365 days |

---

## Access control internals

### Login

- nginx checks every request, except the login page itself, with a sub-request to `/auth`.
  That also covers files it serves directly: recordings, clips and exports.
- Passwords need at least 12 characters and are stored as PBKDF2-SHA256 hashes with 600,000
  rounds.
- A session is a signed token (JWT, HS256) in a cookie. It lasts 24 hours and is extended while
  in use.
- On the first start, the NVR creates the user `admin` and writes a random password to its log.
- `auth.failed_login_rate_limit` limits sign-in attempts per IP address. The starter
  configuration sets `"5/minute;20/hour"`; **without the setting there is no limit**. Despite its
  name it counts successful sign-ins too. Further attempts get HTTP 429. Password changes have
  their own count under the same rule. The counts are kept in memory, so a restart clears them.
- The address comes from `X-Forwarded-For`, which nginx sets. Behind another reverse proxy, list
  that proxy under `auth.trusted_proxies`, or all users share one count.
- HTTPS uses TLS 1.3 only.

### Permissions

| Role | Access |
|---|---|
| `admin` | Everything |
| `viewer` | Live, Review, Explore, Export and Security (incidents) for all cameras; no changes to settings |
| Custom role | As `viewer`, but only for the cameras listed under `auth.roles` |

- Every API route needs admin rights unless it explicitly allows more, so a new route is closed by
  default (`require_admin_by_default` in `frigate/api/auth.py`).
- Routes and files that belong to one camera check that the role includes that camera
  (`frigate/api/media_auth.py`).
- Live messages are filtered per recipient, so a limited role gets no events from other cameras.
- **Black Star.** Face Library photos are for admins. Incidents are cut down to the cameras the user
  may view: photos, route and tracked objects of other cameras are left out. The notes, and the times
  the person was first and last seen, cover the whole incident.
- **Black Star.** Everyone who sees an incident can handle and keep it. Only admins can release a kept
  incident or delete one.
- Changing requests from a browser need the header `X-CSRF-TOKEN`, which protects against forged
  requests from other websites.

### Port 5000

Port 5000 inside the container has **no login** and treats every request as admin. The watchdog
uses it on the internal container network. It is not published in `deploy/docker-compose.yml`
and must stay that way.

### Audit trail

`frigate/blackstar_audit.py` runs before every API route, on file access through nginx and on
commands over the WebSocket. It stores the request's outcome (`ok`, `denied` or `failed`), and never
the request body, because that can contain passwords. The README lists
[what is recorded](../README.md#audit-log).

---

## Interfaces

### Network

| Port | Protocol | Purpose | Published |
|---|---|---|---|
| 8971 | HTTPS | Web app and API, login required | yes |
| 8554 | RTSP | Camera streams for other systems | yes |
| 8555 | TCP and UDP | WebRTC live view | yes |
| 8080 | HTTP | ntfy | yes |
| 5000 | HTTP | Internal API without login | **no** |
| 1984, 5001, 5002, 8082 | HTTP, WebSocket | Internal: go2rtc, FastAPI, WebSocket, JSMPEG | no |

### WebSocket

`wss://<server>:8971/ws` sends JSON messages of the form `{"topic": "...", "payload": ...}`.

| Topic | Contents |
|---|---|
| `events`, `reviews` | New and changed objects and review items |
| `unauthorized_person` | **Black Star.** Unauthorized-person alert |
| `tracked_object_update` | Names, plates and descriptions added later |
| `camera_activity`, `stats` | Current activity and system load |
| `<camera>/<function>/state` | State of a camera function, e.g. `entrance/recordings/state` |

Commands go to `<camera>/<function>/set`. Only admins may send them; `<camera>/ptz` is also open to
users who may view that camera.

- With `ON` or `OFF`: `enabled`, `detect`, `recordings`, `snapshots`, `audio`,
  `audio_transcription`, `motion`, `improve_contrast`, `ptz_autotracker`, `birdseye`,
  `notifications`, `review_alerts`, `review_detections`, `object_descriptions`,
  `review_descriptions`
- With a number: `motion_threshold`, `motion_contour_area`
- With `CONTINUOUS`, `MOTION` or `OBJECTS`: `birdseye_mode`

### MQTT

Largely the same topics, with the prefix `frigate/` (`mqtt.topic_prefix`). MQTT is off by default. It has
**no user rights of its own**: whoever may write to the broker can control the cameras, so protect
the broker with a password.

### Alert message

Webhook and MQTT send the same JSON; its fields are in the
[configuration reference](../README.md#configuration-reference-black-star-options). `reason` is
`unknown`, `expired`, `not_yet_valid` or `spoof`. Only the webhook includes the photo.

### Using the API

All routes are under `https://<server>:8971/api`. Sign in with `POST /login` and
`{"user": "...", "password": "..."}`; the answer sets the session cookie. Other programs can send
the same token as `Authorization: Bearer <token>`. Times are Unix timestamps in seconds.

---

## HTTP API reference

191 routes, listed from the source code. **Access** means:

- **public**: no login needed at the route itself (nginx still asks for a login, except on the
  login routes)
- **signed in**: every user; lists contain only the cameras the user may view
- **camera**: users who may view that camera
- **all cameras**: users who are not limited to certain cameras
- **admin**: admins only

### Login and users

| Method | Route | Access |
|---|---|---|
| GET | `/auth/first_time_login` | public |
| GET | `/auth` | public |
| GET | `/profile` | signed in |
| GET | `/logout` | public |
| POST | `/login` | public |
| GET | `/users` | admin |
| POST | `/users` | admin |
| DELETE | `/users/{username}` | admin |
| PUT | `/users/{username}/password` | signed in |
| PUT | `/users/{username}/role` | admin |

### Cameras and streams

| Method | Route | Access |
|---|---|---|
| GET | `/go2rtc/streams` | signed in |
| GET | `/go2rtc/streams/{stream_name}` | camera |
| PUT | `/go2rtc/streams/{stream_name}` | admin |
| DELETE | `/go2rtc/streams/{stream_name}` | admin |
| GET | `/ffprobe` | admin |
| GET | `/keyframe_analysis` | admin |
| GET | `/ffprobe/snapshot` | admin |
| GET | `/reolink/detect` | admin |
| GET | `/onvif/probe` | admin |
| DELETE | `/cameras/{camera_name}` | admin |
| PUT | `/camera/{camera_name}/set/{feature}` | admin |
| PUT | `/camera/{camera_name}/set/{feature}/{sub_command}` | admin |

### Pictures and video

| Method | Route | Access |
|---|---|---|
| GET | `/{camera_name}` | camera |
| GET | `/{camera_name}/ptz/info` | camera |
| GET | `/{camera_name}/latest.{extension}` | camera |
| GET | `/{camera_name}/recordings/{frame_time}/snapshot.{format}` | camera |
| POST | `/{camera_name}/plus/{frame_time}` | camera |
| GET | `/{camera_name}/start/{start_ts}/end/{end_ts}/clip.mp4` | camera |
| GET | `/vod/{camera_name}/start/{start_ts}/end/{end_ts}` | camera |
| GET | `/vod/{year_month}/{day}/{hour}/{camera_name}` | camera |
| GET | `/vod/{year_month}/{day}/{hour}/{camera_name}/{tz_name}` | camera |
| GET | `/vod/event/{event_id}` | signed in |
| GET | `/vod/clip/{camera_name}/start/{start_ts}/end/{end_ts}` | camera |
| GET | `/events/{event_id}/snapshot.jpg` | camera |
| GET | `/events/{event_id}/thumbnail.{extension}` | camera |
| GET | `/{camera_name}/grid.jpg` | camera |
| DELETE | `/{camera_name}/region_grid` | admin |
| GET | `/events/{event_id}/snapshot-clean.webp` | camera |
| GET | `/events/{event_id}/clip.mp4` | camera |
| GET | `/review/{review_id}/clip.mp4` | camera |
| GET | `/events/{event_id}/preview.gif` | camera |
| GET | `/{camera_name}/start/{start_ts}/end/{end_ts}/preview.gif` | camera |
| GET | `/{camera_name}/start/{start_ts}/end/{end_ts}/preview.mp4` | camera |
| GET | `/review/{event_id}/preview` | camera |
| GET | `/preview/{file_name}/thumbnail.jpg` | signed in |
| GET | `/preview/{file_name}/thumbnail.webp` | signed in |
| GET | `/{camera_name}/{label}/best.jpg` | camera |
| GET | `/{camera_name}/{label}/thumbnail.jpg` | camera |
| GET | `/{camera_name}/{label}/clip.mp4` | camera |
| GET | `/{camera_name}/{label}/snapshot.jpg` | camera |

### Recordings

| Method | Route | Access |
|---|---|---|
| GET | `/recordings/storage` | admin |
| GET | `/recordings/summary` | signed in |
| GET | `/{camera_name}/recordings/summary` | camera |
| GET | `/{camera_name}/recordings` | camera |
| GET | `/recordings/unavailable` | signed in |
| DELETE | `/recordings/start/{start}/end/{end}` | admin |

### Previews

| Method | Route | Access |
|---|---|---|
| GET | `/preview/{camera_name}/start/{start_ts}/end/{end_ts}` | signed in |
| GET | `/preview/{year_month}/{day}/{hour}/{camera_name}/{tz_name}` | signed in |
| GET | `/preview/{camera_name}/start/{start_ts}/end/{end_ts}/frames` | camera |

### Review

| Method | Route | Access |
|---|---|---|
| GET | `/review` | signed in |
| GET | `/review_ids` | signed in |
| GET | `/review/summary` | signed in |
| POST | `/reviews/viewed` | signed in |
| POST | `/reviews/delete` | admin |
| GET | `/review/activity/motion` | signed in |
| GET | `/review/event/{event_id}` | signed in |
| GET | `/review/{review_id}` | signed in |
| DELETE | `/review/{review_id}/viewed` | signed in |
| POST | `/review/summarize/start/{start_ts}/end/{end_ts}` | all cameras |

### Events and triggers

| Method | Route | Access |
|---|---|---|
| GET | `/events` | signed in |
| GET | `/events/explore` | signed in |
| GET | `/event_ids` | signed in |
| GET | `/events/search` | signed in |
| GET | `/events/summary` | signed in |
| GET | `/events/{event_id}` | signed in |
| POST | `/events/{event_id}/retain` | admin |
| POST | `/events/{event_id}/plus` | admin |
| PUT | `/events/{event_id}/false_positive` | admin |
| DELETE | `/events/{event_id}/retain` | admin |
| POST | `/events/{event_id}/sub_label` | admin |
| POST | `/events/{event_id}/recognized_license_plate` | admin |
| POST | `/events/{event_id}/attributes` | admin |
| POST | `/events/{event_id}/description` | admin |
| PUT | `/events/{event_id}/description/regenerate` | admin |
| POST | `/description/generate` | admin |
| DELETE | `/events/{event_id}` | admin |
| DELETE | `/events/` | admin |
| POST | `/events/{camera_name}/{label}/create` | admin |
| PUT | `/events/{event_id}/end` | admin |
| POST | `/trigger/embedding` | admin |
| PUT | `/trigger/embedding/{camera_name}/{name}` | admin |
| DELETE | `/trigger/embedding/{camera_name}/{name}` | admin |
| GET | `/triggers/status/{camera_name}` | admin |

### Exports and cases

| Method | Route | Access |
|---|---|---|
| GET | `/exports` | signed in |
| GET | `/cases` | signed in |
| POST | `/cases` | admin |
| GET | `/cases/{case_id}` | signed in |
| GET | `/cases/{case_id}/download` | signed in |
| PATCH | `/cases/{case_id}` | admin |
| DELETE | `/cases/{case_id}` | admin |
| GET | `/jobs/export` | signed in |
| GET | `/jobs/export/{export_id}` | signed in |
| POST | `/exports/batch` | signed in |
| POST | `/export/{camera_name}/start/{start_time}/end/{end_time}` | camera |
| PATCH | `/export/{event_id}/rename` | admin |
| POST | `/export/custom/{camera_name}/start/{start_time}/end/{end_time}` | camera |
| GET | `/exports/{export_id}` | signed in |
| POST | `/exports/delete` | admin |
| POST | `/exports/reassign` | admin |

### Motion search

| Method | Route | Access |
|---|---|---|
| POST | `/{camera_name}/search/motion` | camera |
| GET | `/{camera_name}/search/motion/{job_id}` | camera |
| POST | `/{camera_name}/search/motion/{job_id}/cancel` | camera |

### Face Library and classification

| Method | Route | Access |
|---|---|---|
| GET | `/faces` | admin |
| POST | `/faces/reprocess` | admin |
| POST | `/faces/train/{name}/classify` | admin |
| POST | `/faces/{name}/create` | admin |
| POST | `/faces/{name}/register` | admin |
| POST | `/faces/recognize` | admin |
| POST | `/faces/{name}/reclassify` | admin |
| POST | `/faces/{name}/delete` | admin |
| PUT | `/faces/{old_name}/rename` | admin |
| PUT | `/lpr/reprocess` | admin |
| PUT | `/reindex` | admin |
| PUT | `/audio/transcribe` | admin |
| GET | `/classification/{name}/dataset` | admin |
| GET | `/classification/attributes` | all cameras |
| GET | `/classification/{name}/train` | admin |
| POST | `/classification/{name}/train` | admin |
| POST | `/classification/{name}/dataset/{category}/delete` | admin |
| POST | `/classification/{name}/dataset/{category}/reclassify` | admin |
| PUT | `/classification/{name}/dataset/{old_category}/rename` | admin |
| POST | `/classification/{name}/dataset/categorize` | admin |
| POST | `/classification/{name}/dataset/{category}/create` | admin |
| POST | `/classification/{name}/train/delete` | admin |
| POST | `/classification/generate_examples/state` | admin |
| POST | `/classification/generate_examples/object` | admin |
| DELETE | `/classification/{name}` | admin |

### Access, incidents and audit log (Black Star)

| Method | Route | Access |
|---|---|---|
| GET | `/faces/access` | admin |
| PUT | `/faces/{name}/access` | admin |
| POST | `/faces/enroll/analyze` | admin |
| GET | `/unauthorized/incidents` | signed in |
| GET | `/unauthorized/incidents/{incident_id}` | camera |
| PUT | `/unauthorized/incidents/{incident_id}/status` | camera |
| POST | `/unauthorized/incidents/{incident_id}/notes` | camera |
| PUT | `/unauthorized/incidents/{incident_id}/keep` | camera; releasing: admin |
| DELETE | `/unauthorized/incidents/{incident_id}` | admin |
| GET | `/audit` | admin |
| GET | `/audit/filters` | admin |
| GET | `/audit/export` | admin |

### Browser push

| Method | Route | Access |
|---|---|---|
| GET | `/notifications/pubkey` | signed in |
| POST | `/notifications/register` | signed in |

### Chat

| Method | Route | Access |
|---|---|---|
| GET | `/chat/tools` | signed in |
| POST | `/chat/execute` | signed in |
| POST | `/chat/completion` | signed in |
| POST | `/vlm/monitor` | signed in |
| GET | `/vlm/monitor` | signed in |
| DELETE | `/vlm/monitor` | signed in |

### Debug replay

| Method | Route | Access |
|---|---|---|
| POST | `/debug_replay/start` | admin |
| POST | `/debug_replay/start_from_export` | admin |
| GET | `/debug_replay/status` | admin |
| POST | `/debug_replay/stop` | admin |

### System and settings

| Method | Route | Access |
|---|---|---|
| GET | `/` | public |
| GET | `/config/schema.json` | public |
| GET | `/version` | public |
| GET | `/stats` | signed in |
| GET | `/stats/history` | admin |
| GET | `/metrics` | signed in |
| GET | `/genai/models` | signed in |
| POST | `/genai/probe` | admin |
| GET | `/config` | signed in |
| GET | `/profiles` | signed in |
| GET | `/profile/active` | signed in |
| GET | `/ffmpeg/presets` | signed in |
| GET | `/config/raw_paths` | admin |
| GET | `/config/raw` | admin |
| POST | `/config/save` | admin |
| PUT | `/config/set` | admin |
| GET | `/vainfo` | signed in |
| GET | `/nvinfo` | signed in |
| GET | `/logs/{service}` | admin |
| POST | `/restart` | admin |
| POST | `/media/sync` | admin |
| GET | `/media/sync/current` | admin |
| GET | `/media/sync/status/{job_id}` | admin |
| GET | `/labels` | signed in |
| GET | `/sub_labels` | signed in |
| GET | `/audio_labels` | signed in |
| GET | `/plus/models` | signed in |
| GET | `/recognized_license_plates` | signed in |
| GET | `/timeline` | signed in |
| GET | `/timeline/hourly` | signed in |

---

## Configuration structure

`config/config.yml` is checked against the schema in `frigate/config/` when the NVR starts. If
something is wrong, the log names the line, and the NVR tries to start in safe mode so the file
can be corrected in the web app.
`{FRIGATE_...}` is replaced by the value from `.env`, so passwords stay out of the file.

| Section | Controls |
|---|---|
| `cameras` | Each camera: streams, detection, zones, recording, PTZ |
| `go2rtc` | Camera connections shared by all functions |
| `detectors`, `model` | Object detection hardware and model |
| `ffmpeg` | Decoding, including the graphics card preset |
| `detect`, `motion`, `objects` | Detection defaults for all cameras |
| `record`, `snapshots`, `review` | What is kept, for how long, and what counts as an alert |
| `face_recognition` | Faces, plus **Black Star** `unauthorized_alerts` and `liveness` |
| `lpr`, `semantic_search`, `classification` | Plates, search, custom classes |
| `audio`, `audio_transcription` | Sounds and speech |
| `genai` | Vision language models |
| `auth`, `proxy`, `tls`, `networking` | Login, single sign-on through a proxy, certificate, ports |
| `mqtt`, `notifications` | Message broker and browser push |
| `profiles`, `camera_groups`, `birdseye`, `live`, `ui`, `timestamp_style` | Display and presets |
| `database`, `logger`, `telemetry`, `environment_vars` | Operation |

Most sections can be overridden per camera. The Black Star options are in the
[configuration reference](../README.md#configuration-reference-black-star-options).

---

## Build, test and release

`Dockerfile.blackstar` has three stages, each based on an image pinned by its digest:

1. **`web-build`** (Node.js 20.19.6): installs the locked packages, checks types, builds the web app.
2. **`web-test`**: ESLint and Vitest.
3. **`blackstar`**: Frigate 0.18.3 (NVIDIA build) with the Black Star web app, back end and
   migrations copied over it.

`./build.sh` runs all three, then the Python unit tests inside the new image, and downloads the
face models with a checksum test. `--save` also writes a file for servers without internet.

GitHub Actions (`.github/workflows/build.yml`) runs Ruff and the web checks on every push to
`main`, pull request and version tag. Pushes and tags also get the full image build with all
Python tests.

| Tests | Location | Command |
|---|---|---|
| Back end | `frigate/test/` (Black Star: `test_blackstar_*.py`) | `./build.sh` |
| Web app | `web/src/**/*.test.ts` | `npx vitest run` in `web/` |
| Python style | `pyproject.toml` | `ruff check frigate` |

---

## Source code map

| Path | Contents |
|---|---|
| `frigate/app.py` | Start-up of all processes |
| `frigate/api/` | HTTP API, one file per area |
| `frigate/api/blackstar.py` | **Black Star.** Access periods, incidents, audit log, face scan |
| `frigate/blackstar_audit.py` | **Black Star.** Audit log |
| `frigate/blackstar_watchdog.py` | **Black Star.** Health alerts |
| `frigate/data_processing/common/face/access.py` | **Black Star.** Access periods |
| `frigate/data_processing/common/face/catalog.py` | **Black Star.** Face models and their licences |
| `frigate/data_processing/common/face/incidents.py` | **Black Star.** Incident files and handling |
| `frigate/data_processing/common/face/liveness.py` | **Black Star.** Liveness check |
| `frigate/data_processing/common/face/model.py` | Face embeddings and comparison |
| `frigate/data_processing/common/face/ntfy.py` | **Black Star.** Phone notifications |
| `frigate/data_processing/common/face/pose.py` | **Black Star.** Pose check for the face scan |
| `frigate/data_processing/common/face/unauthorized.py` | **Black Star.** Alert and incident rules |
| `frigate/data_processing/real_time/unauthorized_monitor.py` | **Black Star.** Runs alerts and tracking photos |
| `frigate/config/` | Settings schema |
| `frigate/comms/` | Dispatcher, WebSocket, MQTT, browser push |
| `frigate/genai/` | Vision language model providers and prompts |
| `migrations/` | Database updates |
| `web/src/pages/`, `web/src/views/` | Pages of the web app |
| `web/src/components/blackstar/` | **Black Star.** Face scan, access periods, incident handling, AI overlay, camera picker |
| `web/public/locales/` | Texts in English (`en`) and Arabic (`ar`) |
| `deploy/` | Compose file, starter configuration, backup and set-up scripts |

---

## Technical limits

- **One server.** All parts run on one machine, and SQLite does not support several NVR servers
  sharing a database. There is no automatic failover.
- **Backups leave out video.** Recordings are protected only by the disks they are on.
- **MQTT and port 5000 bypass user rights**, as described above.
- **Sign-in attempts are unlimited** if `config.yml` has no `auth.failed_login_rate_limit`. The
  starter configuration sets it; configurations made before it was added need the line.
- **Recognition accuracy has not been measured on site.** See
  [Known limitations](../README.md#known-limitations) for this and other limits in use.
