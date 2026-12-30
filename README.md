<p align="center">
  <img alt="Black Star" src="tools/blackstar/blackstar-logo-source.png" width="240">
</p>

# Black Star NVR

AI network video recorder for IP cameras, with real-time person detection, 24/7
recording and **face recognition at building entrances**. It recognises enrolled
staff and visitors, flags unknown faces and expired visitor passes, sends the
guard a phone alert with the face photo, and keeps photographing a flagged person
every few seconds as they move through the building.

Everything runs on a server at the customer's site. Video, faces and alerts never
leave the building (see [Phone alerts](#phone-alerts) for the one optional relay).

---

## Contents

1. [Features](#features)
2. [Screenshots](#screenshots)
3. [How it works](#how-it-works)
4. [Hardware requirements and sizing](#hardware-requirements-and-sizing)
5. [Network and ports](#network-and-ports)
6. [Installation](#installation): [what happens after you clone](#what-happens-after-you-clone) ·
   [Linux](#linux-setup-ubuntu) · [Windows](#windows-setup) · [offline server](#offline-server) ·
   [updating](#updating-to-a-new-version)
7. [First start](#first-start)
8. [Adding cameras](#adding-cameras)
9. [Face Library, access periods and alerts](#face-library-access-periods-and-alerts)
10. [Phone alerts](#phone-alerts)
11. [Vision language models (optional)](#vision-language-models-optional)
12. [Configuration reference (Black Star options)](#configuration-reference-black-star-options)
13. [Operations: updates, backup, logs](#operations-updates-backup-logs)
14. [Security and privacy](#security-and-privacy)
15. [Troubleshooting](#troubleshooting)
16. [Building from source and running the tests](#building-from-source-and-running-the-tests)
17. [Known limitations](#known-limitations)
18. [Licence](#licence)

---

## Features

**Video**
- Live view in the browser with low latency (WebRTC / MSE) and an RTSP restream for other systems
- 24/7 and motion-based recording with separate retention periods, timeline review, search and export
- Real-time object detection (people, vehicles, other objects) on CPU or GPU, with zones and masks
- One connection per camera stream, shared by recording, detection and live view

**Face recognition (Black Star)**
- Face Library: enrol people by name; recognised names appear on the person in Live, Review and Explore
- **Guided face scan**: enrolment from any camera, which walks the person through five poses
  (front, left, right, up, down; 3 photos each) so they are recognised when not looking at the camera
- **Access periods**: each person is permanent or authorised only between two dates and times
  (visitor passes, contractors, temporary staff)
- **Unauthorized-person alerts**, raised when
  - a face is captured clearly *N* times (default 3) without matching anyone in the Face Library, or
  - an enrolled person is seen outside their access period ("access expired" / "not yet valid")
- **Live AI overlay**: authorized people in green with their name, unauthorized in red
- **Tracking photos**: while a flagged person is in view, a photo is saved every 10 s (configurable)
- **Incidents**: sightings of the same unknown face on several cameras within 30 minutes are grouped
  into one incident with a timeline of photos (Security page)
- **Incident handling**: guards take on an incident, add notes and close it with a result; everyone
  sees who did what and when, and important incidents can be kept past the retention period
- Alerts in the web app (panel + sound), browser push, **phone push via a private ntfy server**,
  MQTT, and an optional webhook (JSON with the face image) for access-control, VMS or messaging systems
- Automatic deletion of incidents, face crops and tracking photos after a retention period
  (default 14 days, checked hourly)

**Platform**
- Role-based users (admin / viewer, per-camera access), HTTPS, sign-in attempt limit
- **[Audit log](#audit-log)**: who signed in, watched footage or incidents, or changed people, users
  or settings, with CSV export
- HTTP API and MQTT for integration
- Runs as Docker containers; installs offline from an image file

---

## Screenshots

**Live view**: every camera at a glance, with the latest detections along the top. The **+** tile
adds a camera.

![Live view with six cameras](docs/screenshots/live.jpg)

**Camera groups**: the **+** in a group opens this picker. Switch cameras on or off for the group,
or add a new camera straight into it.

![Picking the cameras in a group](docs/screenshots/add-cameras.jpg)

**Review**: alerts and detections from every camera, with a timeline.

![Review page](docs/screenshots/review.jpg)

**Explore**: every tracked person, vehicle and bicycle, searchable by camera, label and date.

![Explore page](docs/screenshots/explore.jpg)

**Face Library**: recent recognitions with the name, or *Unknown* / *Unauthorized*, and the
match score.

![Face Library, recent recognitions](docs/screenshots/faces.jpg)

**Security**: one incident per unauthorized person, with the cameras they passed and the
tracking photos.

![Security page with an incident](docs/screenshots/security.jpg)

**Face model choice**: each model shows its licence and what it allows before you save.

![Face recognition settings](docs/screenshots/face-model.jpg)

**Built-in documentation**: this guide, searchable inside the app and available offline.

![Documentation page](docs/screenshots/docs.jpg)

*The screenshots come from a test system. The camera feeds are stock and Creative Commons
video clips (credited in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md#screenshot-footage)),
and face recognition was off on them. Faces on the Face Library and Security pages are
blurred, and the names are fictional.*

---

## How it works

```
 IP cameras ──RTSP──▶ go2rtc (one connection per stream)
                         │
          ┌──────────────┼───────────────────────────┐
          ▼              ▼                           ▼
      recording      detect stream (sub-stream,    live view
      (main stream,  e.g. 1280x720 @ 5 fps)        (WebRTC/MSE)
      copied, not        │
      re-encoded)        ▼
                   motion ▶ object detector (person)
                         │
                         ▼
                   face detector ▶ face embedding (selectable model) ▶ Face Library match
                         │
                         ▼
                   Black Star access check ── authorized ──▶ green name
                         │
                    unauthorized
                         ▼
             red label · incident · tracking photos · web alert · push · ntfy · webhook · MQTT
```

- Recording copies the camera's own H.264/H.265 stream, so it costs almost no CPU.
- Detection runs on a lower-resolution **sub-stream**, and only where there is motion.
- Face recognition runs only on detected people, and only while a face is visible.

The technology stack, internal processes, every function, the data stored and the full API are in
the [technical documentation](docs/TECHNICAL.md).

---

## Hardware requirements and sizing

### Minimum and recommended

| | Minimum (pilot, ≤ 4 cameras) | Recommended production |
|---|---|---|
| OS | Ubuntu 22.04/24.04 LTS (x86-64) | Ubuntu 24.04 LTS Server |
| CPU | 4 cores (Intel Core i5 8th gen / Ryzen 5) | see sizing table |
| RAM | 8 GB | see sizing table |
| GPU | NVIDIA with 6 GB VRAM (GTX 16xx / RTX 20xx or newer) | NVIDIA RTX or data-centre GPU, 8 GB+ VRAM |
| NVIDIA driver | a driver supporting CUDA 12 (545 or newer) | latest production branch |
| System disk | SSD, 64 GB free (the image is ~16 GB) | SSD, 128 GB+ |
| Recording disk | any | dedicated RAID 1/5/6/10 volume, surveillance-rated HDDs |
| Network | 1 GbE | 1 GbE (10 GbE above ~150 Mbps of camera traffic) |

A GPU is recommended for the ArcFace and AuraFace face models and for hardware video decoding.
Without a GPU, use the SFace or FaceNet face model (CPU, lower accuracy) and CPU decoding, and
plan for roughly twice the CPU. See [Choosing a face model](#choosing-a-face-model).

### Sizing by number of cameras

Assumes each camera provides a main stream for recording and a 1280x720 sub-stream for detection
at 5 fps, GPU video decoding, and face recognition on the entrance cameras.

| Site | Cameras | CPU | RAM | GPU | Shared memory (`shm_size`) |
|---|---|---|---|---|---|
| Small | up to 8 | 6–8 cores (Core i7 / Ryzen 7 / Xeon E-2300) | 16 GB | RTX 3060 12 GB, RTX 4060 8 GB, RTX A2000, T4 | 512 MB |
| Medium | 9–24 | 12–16 cores (Xeon Silver / EPYC) | 32 GB | RTX 4000 Ada 20 GB, RTX A4000, L4 | 1 GB |
| Large | 25–48 | 24+ cores | 64 GB | L4 / RTX A4000, or two GPUs | 2 GB |
| Above 48 | — | split across several servers (about 40 cameras each) | | | |

These figures are planning estimates. Confirm them in a pilot with the customer's own cameras,
because detection load depends on how busy each scene is.

**Measured on the development machine** (Core i7-14650HX, 16 GB RAM, RTX 4060 Laptop 8 GB):
- object detection (OpenVINO on the CPU): **about 10 ms per inference**, i.e. ~100 inferences/s
  per detector instance;
- NVR container with face recognition loaded, idle: **about 2.6 GB RAM**.

**Planning rules**
- **Object detection**: one CPU detector handles roughly 10–15 busy cameras at 5 fps. Add more
  `openvino` detector instances (about one per 4 CPU cores) or use a GPU detector for more.
- **RAM**: about 3 GB base (with face recognition) plus 150–250 MB per camera.
- **GPU memory**: about 2–3 GB for the face models plus about 100 MB per decoded camera stream.
- **Shared memory**: `(width × height × 1.5 × 20 + 270480)` bytes per camera, plus 40 MB.
  At 1280x720 that is ~27 MB per camera.
- **Face recognition** runs only when a person's face is visible; it adds GPU load at entrances,
  not per camera. Library size: designed and tested for tens to a few hundred enrolled people.
  Validate larger watchlists in a pilot before committing.

### Recording storage

```
GB per camera per day  =  bitrate in Mbps × 10.8
```

| Camera stream | Typical bitrate | Per day | 30 days, 24/7 |
|---|---|---|---|
| 1080p H.264 | 4 Mbps | 43 GB | 1.3 TB |
| 4 MP H.265 | 4 Mbps | 43 GB | 1.3 TB |
| 4K (8 MP) H.265 | 8 Mbps | 86 GB | 2.6 TB |
| 1080p H.265 | 2 Mbps | 22 GB | 0.65 TB |

Example: 16 cameras at 4 Mbps, 30 days continuous → 16 × 1.3 TB = **~21 TB usable** (plan
~25 TB for headroom). Recording **motion only** instead of 24/7 typically cuts this by 50–80%,
depending on how busy the scenes are. Use H.265 on the cameras where possible.

Incidents, face crops and tracking photos are small (about 100–200 KB per photo) and are deleted
after `retain_days`.

---

## Network and ports

| Port | Protocol | Purpose | Expose to |
|---|---|---|---|
| 8971 | HTTPS | Web UI and API (login required) | security office LAN / VPN |
| 8554 | RTSP | Restream of camera feeds to other systems (VMS) | LAN, only if needed |
| 8555 | TCP + UDP | WebRTC live view | same clients as 8971 |
| 8080 | HTTP | ntfy server for guards' phones | guards' Wi-Fi / VPN |
| 5000 | HTTP | internal API, **no authentication** | **never publish** |

- The server needs to reach every camera on its RTSP port (usually 554).
- Put cameras on their own VLAN without internet access where possible.
- Remote access: use a VPN. Do not forward 8971 to the internet.
- Bandwidth into the server = the sum of all camera main-stream and sub-stream bitrates.

---

## Installation

| Your machine | Follow | Use it for |
|---|---|---|
| Ubuntu 22.04 / 24.04 server | [Linux setup](#linux-setup-ubuntu) | Client sites and anything that must run 24/7 |
| Windows 11 PC | [Windows setup](#windows-setup) | Demonstrations, testing, development |
| Server without internet | [Offline server](#offline-server) | Build on another machine, carry the image over |

All three use the same source, the same `./build.sh` and the same `deploy/` folder.

### What happens after you clone

Cloning only downloads the source. One command then builds, tests and prepares everything:

```
git clone ─▶ ./build.sh ─▶ image blackstar-nvr:0.18.3 ─▶ copy deploy/ ─▶ docker compose up -d
```

`./build.sh` stops at the first step that fails:

| Step | What it does | If it fails |
|---|---|---|
| 1. Web checks | Installs the exact npm packages from `package-lock.json`, then type-checks, lints and unit-tests the web UI in a Node.js container | Usually no internet, or less than 8 GB of memory for Docker |
| 2. Image build | Builds the web UI and adds it, with the Black Star Python code, to the pinned base image | Usually a full disk |
| 3. Python tests | Runs the full Python test suite inside the image it just built | Do not install this build; keep the output |
| 4. Face models | Downloads the face detector, AuraFace and SFace into `deploy/config/model_cache/` and checks each file against its published SHA-256 | Run `./build.sh --models-only` again |

- **Nothing else to install.** Only Docker 23 or newer and Git are needed; Node.js, Python and the
  NVIDIA base image all come in containers pinned by digest in `Dockerfile.blackstar`, so every
  machine builds the same thing from the same commit.
- **First build:** about 6 GB of downloads, 40 GB of free disk, 8 GB of RAM and 15–30 minutes,
  depending on the connection. Later builds reuse the cached layers.
- **No camera, password or face data** is needed to build, and none ends up in the image.
- ArcFace is not downloaded: its licence does not allow client installations.
- `docker inspect blackstar-nvr:0.18.3` shows the commit the image was built from (label
  `org.opencontainers.image.revision`; `-dirty` means the source had uncommitted changes).

| Option | Effect |
|---|---|
| `./build.sh` | Everything above |
| `./build.sh --save` | Also writes both images to `blackstar-nvr-0.18.3.tar.gz`, with a checksum, for an offline server |
| `./build.sh --models-only` | Only downloads the face models |
| `./build.sh --no-models` | Skips the models; the NVR downloads them on its first start instead |
| `./build.sh --no-tests` | Skips the web checks and Python tests. Not for a client installation |

Every push to `main` runs the same `./build.sh` on GitHub Actions (`.github/workflows/build.yml`),
so a commit with a green check has been built and tested on a clean Linux machine.

### Linux setup (Ubuntu)

**1. NVIDIA driver**

```sh
sudo ubuntu-drivers install
sudo reboot
```

After the restart `nvidia-smi` must show the GPU. If Secure Boot is on, the installer asks for a
password and the server asks for it once on a blue screen at the restart: choose *Enroll MOK*.

**2. Docker and the NVIDIA Container Toolkit**

```sh
# Docker Engine and the Compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # then log out and back in

# NVIDIA Container Toolkit (lets containers use the GPU)
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
  sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update && sudo apt-get install -y git nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker

# check: this must print the GPU
docker run --rm --gpus all ubuntu nvidia-smi
```

**3. Access to the source**

The repository is private. Give the server its own read-only key instead of a personal login:

```sh
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Add the printed line on GitHub under the repository's *Settings → Deploy keys*, without write
access. If the server already has that key file, skip `ssh-keygen` and use the existing one.

**4. Clone and build**

```sh
git clone git@github.com:Muammal/Blackstar-AI-Powered-NVR.git ~/blackstar-nvr
cd ~/blackstar-nvr
git checkout <release tag or commit>   # the version that was tested; leave out for the newest
./build.sh
```

It ends with `==> Done: blackstar-nvr:0.18.3 (<commit>)`.

**5. Create the site folder**

Mount the recordings disk first, for example at `/srv/blackstar`, and add it to `/etc/fstab` so it
returns after a restart. Then:

```sh
sudo mkdir -p /opt/blackstar && sudo chown $USER /opt/blackstar
cp -r ~/blackstar-nvr/deploy/. /opt/blackstar/
cd /opt/blackstar
cp .env.example .env && chmod 600 .env
cp config/config.yml.example config/config.yml
```

**6. Fill in the settings**

Edit `.env` and `config/config.yml` as described in [Site settings](#site-settings).

**7. Start**

```sh
docker compose up -d
docker compose ps          # after about a minute blackstar-nvr is "healthy"
```

Continue with [First start](#first-start), then [Phone alerts](#phone-alerts)
(`./setup-ntfy.sh`). The containers start again by themselves after a restart of the server.

**8. Turn on the nightly backup**

```sh
sudo ./backup.sh
sudo ./backup.sh --install-timer
```

Copy `backup.key` to a safe place away from the server. See [Backups](#backups).

Docker opens its published ports past `ufw`, so a `ufw deny` rule does not close them. Limit who
can reach the server on the network's firewall or VLAN. See [Network and ports](#network-and-ports).

### Windows setup

For demonstrations and testing. Do not use it for a client site: Docker Desktop stops when the
user signs out, and there is no systemd for the nightly backup. Docker Desktop also needs a paid
subscription in larger companies and in government organisations; Docker Engine on Linux does not.

**1. Install the tools**

You need Windows 11 with virtualisation enabled in the BIOS, 16 GB of RAM, an NVIDIA GPU and its
normal Windows driver. In PowerShell **as administrator**:

```powershell
wsl --install --no-distribution
winget install Git.Git
winget install Docker.DockerDesktop
```

Restart, open Docker Desktop once, and turn on *Settings → General → Start Docker Desktop when
you sign in*. Check that containers can use the GPU:

```powershell
docker run --rm --gpus all ubuntu nvidia-smi
```

**2. Clone and build**

Open **Git Bash** from the Start menu. The scripts are Bash scripts and do not run in PowerShell or
Command Prompt. (Typing `bash` in PowerShell starts WSL, not Git Bash.)

```sh
git clone https://github.com/Muammal/Blackstar-AI-Powered-NVR.git /c/blackstar-nvr
cd /c/blackstar-nvr
./build.sh
```

The repository is private: Git opens a browser window to sign in to GitHub.

**3. Create the site folder**

Keep it outside OneDrive; syncing a live database damages it.

```sh
mkdir -p /c/blackstar
cp -r /c/blackstar-nvr/deploy/. /c/blackstar/
cd /c/blackstar
cp .env.example .env
cp config/config.yml.example config/config.yml
```

**4. Fill in the settings and start**

Edit `.env` and `config\config.yml` (see [Site settings](#site-settings)). Write Windows paths with
forward slashes, for example `BLACKSTAR_STORAGE=D:/blackstar-storage`. Then:

```sh
docker compose up -d
docker compose ps          # after about a minute blackstar-nvr is "healthy"
```

Continue with [First start](#first-start). The address on the same PC is `https://localhost:8971`.

**5. Phone alerts and other devices**

`setup-ntfy.sh` asks for passwords, which needs a real console. Run it from PowerShell:

```powershell
cd C:\blackstar
& "C:\Program Files\Git\bin\bash.exe" ./setup-ntfy.sh
```

To let phones and other PCs on the same network connect, allow the ports in PowerShell **as
administrator**:

```powershell
New-NetFirewallRule -DisplayName "Black Star NVR" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8971,8555,8080 -Profile Private
New-NetFirewallRule -DisplayName "Black Star NVR WebRTC" -Direction Inbound -Action Allow -Protocol UDP -LocalPort 8555 -Profile Private
```

**6. Backups**

`./backup.sh` and `./restore.sh` work in Git Bash, without `sudo`. `--install-timer` is for Linux
only; run a backup by hand before you change anything important.

### Site settings

`.env` holds the passwords and addresses. `config/config.yml` holds the cameras and refers to those
values as `{FRIGATE_...}`. **Every `{FRIGATE_...}` name in `config.yml` must have a non-empty value in
`.env`, or the NVR refuses to start.**

| In `.env` | Set it to |
|---|---|
| `TZ` | The site's time zone, e.g. `Asia/Baghdad` |
| `BLACKSTAR_STORAGE` | The recordings disk, e.g. `/srv/blackstar/storage` |
| `BLACKSTAR_SHM_SIZE` | From the [sizing table](#sizing-by-number-of-cameras) |
| `FRIGATE_CAM1_USER`, `FRIGATE_CAM1_PASSWORD` | The camera's login; add one pair per camera login |
| `FRIGATE_PUBLIC_URL` | The address guards open, e.g. `https://192.168.1.10:8971` |
| `NTFY_BASE_URL` | The same server on port 8080, e.g. `http://192.168.1.10:8080` |
| `FRIGATE_NTFY_TOKEN` | Leave `change-me`; `./setup-ntfy.sh` fills it in |
| `BLACKSTAR_SITE_NAME` | The name shown in system alerts |
| `BLACKSTAR_AUDIT_DAYS` | Days to keep the [audit log](#audit-log) (365; `0` = forever) |
| `BACKUP_DIR` | A NAS or second disk |

In `config/config.yml`, set the address of the first camera, or remove the example camera and
[add cameras](#adding-cameras) in the web UI.

The files in the site folder:

| File | Purpose |
|---|---|
| `docker-compose.yml` | the NVR, the health watchdog, the ntfy phone-alert server and the optional local AI (ollama) |
| `.env.example` | site settings and secrets (camera passwords, ntfy token, URLs) |
| `config/config.yml.example` | starter configuration with face recognition and alerts enabled |
| `setup-ntfy.sh` | creates the guards' and the NVR's ntfy accounts and token |
| `setup-vlm.sh` | optional: downloads local vision language models and prints the config block |
| `backup.sh` | encrypted backup of settings, database, Face Library and incidents; `--install-timer` runs it nightly |
| `restore.sh` | checks (`--check`) or restores a backup |
| `.gitignore` | keeps `.env`, `config.yml`, recordings and ntfy data out of git |

### Offline server

Docker, the NVIDIA driver and the Container Toolkit must already be on the server
([Linux setup](#linux-setup-ubuntu), steps 1 and 2).

On a machine with internet, Linux or Windows (Git Bash):

```sh
./build.sh --save
```

Copy `blackstar-nvr-0.18.3.tar.gz` (the NVR and the phone-alert server), its `.sha256` file and the
`deploy/` folder, which now contains the face models, to the server. Then on the server:

```sh
sha256sum -c blackstar-nvr-0.18.3.tar.gz.sha256
gunzip -c blackstar-nvr-0.18.3.tar.gz | docker load
```

Continue with step 5 of the Linux setup, copying from your `deploy/` folder. In `.env` set
`NTFY_IMAGE=blackstar-ntfy:0.18.3` and leave `NTFY_UPSTREAM_BASE_URL` empty.

### Updating to a new version

Make a backup and keep the old image, so you can go back:

```sh
cd /opt/blackstar && sudo ./backup.sh
docker tag blackstar-nvr:0.18.3 blackstar-nvr:before-update

cd ~/blackstar-nvr && git fetch --tags && git checkout <new release tag or commit>
./build.sh

cp deploy/docker-compose.yml deploy/*.sh /opt/blackstar/   # your .env and config.yml stay
cd /opt/blackstar && docker compose up -d
```

If `./build.sh` prints a new version number, set `BLACKSTAR_VERSION` in `.env` to it before the last
command. To go back, set `BLACKSTAR_VERSION=before-update` and run `docker compose up -d`; if the
new version changed the database, also restore the backup.

---

## First start

1. Wait about a minute, then check the containers: `docker compose ps` (state `healthy`).
2. Get the generated admin password: `docker logs blackstar-nvr 2>&1 | grep -i password`
3. Open `https://<server-ip>:8971`, accept the certificate warning (self-signed; see
   [Security](#security-and-privacy) to install your own), log in as `admin`, and **change the
   password** (Settings → Users).
4. The face models are already in `config/model_cache` if `./build.sh` fetched them and you
   copied `deploy/` afterwards. Otherwise the NVR downloads them on the first start (a few
   hundred MB, internet needed once).

---

## Adding cameras

In the web UI: **Settings → Cameras → Add camera**, enter the camera's IP and credentials; the
wizard finds the RTSP streams. Or edit `config/config.yml` (see the example) and restart.

Common RTSP paths:

| Brand | Main stream | Sub-stream |
|---|---|---|
| Hikvision / EZVIZ / HiLook | `/Streaming/Channels/101` | `/Streaming/Channels/102` |
| Dahua / Imou / Amcrest | `/cam/realmonitor?channel=1&subtype=0` | `...&subtype=1` |
| Axis | `/axis-media/media.amp` | `/axis-media/media.amp?resolution=640x360` |
| Uniview | `/unicast/c1/s0/live` | `/unicast/c1/s1/live` |

**Camera settings that matter for face recognition**
- Entrance cameras: mount at about 2–2.5 m, facing people as they walk in. In the detect stream
  a face must be at least ~27x27 px (`min_area: 750`); aim for 40 px or more. With a 1080p camera
  and a normal lens that is roughly 2–4 m from the door.
- Avoid strong backlight from glass doors; enable WDR on the camera.
- Sub-stream 1280x720 (or 704x576) at 5–10 fps; keyframe interval = frame rate (1 s).
- Use H.264 or H.265; disable "smart codec" features (H.264+/H.265+) if the picture stutters.

---

## Face Library, access periods and alerts

1. **Face Library → Add Face**: enter the name, choose **Permanent** or a **Temporary** access
   period (from–until), then run the **guided face scan** from a camera: the person follows the
   on-screen poses for about a minute.
2. To change a period later: Face Library → the person → *Access period*.
3. **Live**: turn on the AI overlay to see green names and red "Unauthorized" or
   "Name (access expired)" labels.
4. **Security** page: incidents with the face that raised the alert, cameras, times and the
   tracking photos. See [Handling incidents](#handling-incidents).
5. Alerts appear as a panel with a sound in the web app, as browser push notifications for
   logged-in users (Settings → Notifications), on guards' phones (ntfy), and over MQTT/webhook.

Deleting all of a person's photos removes them from the Face Library and clears their access period.

### Handling incidents

Everyone with a login sees the **Security** page. Users limited to some cameras get only the
incidents, photos and route from those cameras.

1. Open the incident from the list, or from the link in an alert, and press **I'll handle it**.
   The others then see who is on it; someone else can still take over.
2. Add notes: what happened, what was done.
3. Press **Close incident** and choose the result:
   - *Unauthorized person*: they had no permission to be there.
   - *Allowed to be there*: enrol them in the Face Library or correct their access period.
   - *System mistake*: an enrolled person was not recognised, or it was not a real person. During
     the pilot, these show where to improve the camera position or the enrolment.

If the person is seen again more than 5 minutes after closing, the incident returns to **Open** as
"Seen again". A closed incident can be reopened.

- Every step is stored with the user's name and the time. Notes and steps cannot be changed or
  removed in the web app. Everyone who can open the incident sees all its notes, also those from
  guards of other cameras.
- **Keep incident** protects it from automatic deletion. Everyone can keep an incident; only an admin
  can release it. It covers the photos and notes, **not the video**: export the video as well.
  Kept incidents hold face photos past `retain_days`, so check the **Kept** list regularly.
- Only admins can delete an incident, and a kept one must be released first.

### Liveness check

Face recognition alone can be fooled by a printed photo or a phone held up to the camera. The
liveness check looks at each face that matches someone, together with the area around it, and
scores how likely it is a real face rather than a print or a screen. Scores of several captures
are averaged before a decision.

| `face_recognition.liveness.mode` | What happens |
|---|---|
| `off` | No check |
| `monitor` | Scores are measured and written to the NVR log; no alerts. Use it during the pilot |
| `warn` | A recognized face that looks like a photo or screen raises an alert "Name (possible photo or screen)" on the Security page and on guards' phones |
| `block` | As `warn`, and the green name is only shown once the face has passed the check |

`threshold` (default 0.5) is the average real-face score below which a face counts as a possible
photo or screen; `min_frames` (default 3) is how many captures are averaged. Unauthorized alerts
must be on for `warn` and `block` to alert.

Limits, to tell the client plainly:

- It is a passive, single-camera check (models: MiniFASNet by Minivision, Apache 2.0, shipped in
  the image). It catches typical prints and screens at a normal distance; it does not stop masks
  or a well-made replay on a large screen, and it is not a certified anti-spoofing system.
- Results depend on camera angle, resolution and lighting. **Run `monitor` at the site first**:
  walk past each entrance camera, then hold a printed photo and a phone showing an enrolled
  person, and compare the scores in the log (`Liveness for …`) before choosing `threshold` and
  switching to `warn`. On the development footage it has not yet been validated.
- Guards stay in the loop: an alert means "check this person", not proof of fraud.

### Choosing a face model

The face model turns each face into a numeric fingerprint that is matched against the Face
Library. Black Star offers five, and **their licences differ**. Choose one in
**Settings → Enrichments → Face recognition** (each choice shows its licence and restrictions
there) or with `face_recognition.model` in `config.yml`. The NVR also writes the chosen model's
licence to its log at start-up.

| `model` | Licence of the weights | Commercial use | Accuracy | Hardware | Download |
|---|---|---|---|---|---|
| `auraface` | Apache 2.0 | **Allowed** (keep the Apache notice) | Close to ArcFace on frontal faces; weaker on side views and age gaps | GPU recommended | 261 MB |
| `arcface` | InsightFace: non-commercial research only | **Not allowed** without a commercial licence from InsightFace | Best, including side views and age gaps | GPU recommended | 261 MB |
| `sface` | Apache 2.0 | Allowed by the file licence; training data undocumented, have it checked | Lower | CPU | 39 MB |
| `facenet` | Unverified | Unverified; check before commercial use | Lowest | CPU | 94 MB |
| `custom` | Whatever applies to your file | Your responsibility | Depends on the model | Depends | none |

Restrictions in detail:

- **AuraFace** (fal.ai, [huggingface.co/fal/AuraFace-v1](https://huggingface.co/fal/AuraFace-v1)):
  the publisher says it was trained on a commercial dataset to allow commercial use, and that
  the dataset may not cover every ethnicity equally well. Test it at the site before relying on it.
  **This is the recommended model for client installations** until another licence is in place.
- **ArcFace** (InsightFace glintr100): the weights are for non-commercial research only.
  Installing it for a client, paid or free, needs a commercial licence from InsightFace
  (recognition-oss-pack@insightface.ai). Fine for internal testing and demonstrations.
- **SFace** (OpenCV Zoo): the files are Apache 2.0, but which dataset this file was trained on
  is not documented, and the SFace paper used research-only datasets.
- **FaceNet**: the licence of the weights has not been confirmed.
- **Custom**: point `custom_model_path` at an ONNX file, for example a commercially licensed
  InsightFace model or a model fine-tuned on the client's own consented data. It must take one
  112×112 RGB face scaled to [-1, 1] (the InsightFace/ArcFace convention) and output one
  embedding vector. Put it under `/config`, e.g. `/config/models/client_face.onnx`.

Switching model needs a restart. **Nobody has to enrol again**: the Face Library keeps the
photos, and they are re-processed with the new model when the NVR starts. Matching scores are
not identical between models, so re-check `recognition_threshold` on site after a switch.

Downloads come from pinned versions, and AuraFace and SFace are checked against their published
SHA-256 before use. For an offline server, copy the file into `config/model_cache/facedet/`
(`auraface.onnx`, `sface.onnx` or `arcface.onnx`) from a machine that has downloaded it.

**Measured on Black Star test footage** (2026-12-09; one entrance camera, 4 enrolled people
with one photo each, 29 face crops of 2 enrolled people and 171 of unenrolled or unrecognised
faces; CPU only). Each model's confidence curve is calibrated so it accepts the same share of
different-person pairs as ArcFace, so the rows compare like for like:

| Model | Enrolled crops named correctly at confidence ≥ 0.9 | Unknown crops wrongly named | CPU time per face |
|---|---|---|---|
| ArcFace | 21 / 29 | 0 / 171 | ~300 ms |
| AuraFace | 14 / 29 | 0 / 171 | ~70 ms |
| SFace | 6 / 29 | 0 / 171 | ~18 ms |

The crops were labelled by ArcFace itself, which flatters ArcFace, and the sample is small. Treat
these numbers as a smoke test, not an accuracy figure. Enrolling several photos per person (the
guided face scan) raises recognition for every model. With SFace, expect many people to stay
"unknown" until they are close to the camera.

---

## Phone alerts

Guards get instant notifications with the face photo, camera, time and a link to the incident,
through a private [ntfy](https://ntfy.sh) server that runs next to the NVR (`ntfy` service in
`docker-compose.yml`).

1. In `.env` set `NTFY_BASE_URL` (the address phones use, e.g. `http://192.168.1.10:8080`) and
   `FRIGATE_PUBLIC_URL` (the NVR address used in alert links).
2. `docker compose up -d`, then `./setup-ntfy.sh`. It asks you to choose passwords for:
   - `guards`, read-only, which security staff use in the app;
   - `blackstar-nvr`, send-only. Its token is written into `.env` automatically.
3. On each guard's phone: install the **ntfy** app (Android / iOS), add the server
   `NTFY_BASE_URL`, log in as `guards`, subscribe to the topic `security-alerts`. On Android
   allow the app to ignore battery optimisation.

Offline sites: iPhones receive instant notifications only through Apple's push service. With
`NTFY_UPSTREAM_BASE_URL=https://ntfy.sh` (the default in `.env.example`), ntfy.sh receives a
message ID only, never the text or photo. Leave it empty for a site with no internet; Android
phones then keep their own connection to the local server.

---

## Vision language models (optional)

A vision language model (VLM) running on the server adds:
- **descriptions** of tracked people and vehicles ("man in a grey hoodie carrying a box towards
  the side door"), searchable in Explore once semantic search is on;
- **alert summaries** in Review, so guards can skim many alerts quickly;
- the **Chat** page: questions in plain language, such as "who came through the entrance
  after 6 pm?", answered from the NVR's own events.

A VLM does **not** identify people: names still come from the face model. Do not use a VLM, or
a cloud AI service, to recognise faces.

The models run in the optional `ollama` service next to the NVR, with no published port, so
camera images and questions stay on the server. The NVR can also use OpenAI, Azure OpenAI or
Gemini, but that sends camera images off the site; check the client's data-protection rules first.

### Models

| Model | Download | GPU memory | Licence | Use |
|---|---|---|---|---|
| `qwen3-vl:8b` | 6.2 GB | ~8 GB | Apache 2.0 | **Recommended**: descriptions and chat on a 16 GB GPU |
| `qwen3-vl:4b` | 3.3 GB | ~5 GB | Apache 2.0 | Small and fast: descriptions, or little free GPU memory |
| `qwen3-vl:32b` | 20.9 GB | ~24 GB | Apache 2.0 | Most capable Qwen, for the Chat page; 32–48 GB GPU |
| `qwen2.5vl:7b` | 6.0 GB | ~8 GB | Apache 2.0 | Previous Qwen generation |
| `mistral-small3.2:24b` | 15.2 GB | ~18 GB | Apache 2.0 | Strong reasoning and chat; 24 GB GPU |
| `gemma3:12b` | 8.2 GB | ~10 GB | Gemma Terms of Use | Commercial use under Google's terms and prohibited-use policy |

Not offered: Llama 3.2 Vision (its licence withholds the vision-model rights from EU users),
LLaVA and MiniCPM-V (research or registration-only licences).

GPU memory is on top of the NVR's own use (2–3 GB plus about 100 MB per stream). The NVR,
the face model and the VLM can share one GPU if it has enough memory; otherwise add a second GPU.
Descriptions are written after the event, so they never delay an alert.

### Setup

```sh
cd /opt/blackstar
./setup-vlm.sh --list                      # models and licences
./setup-vlm.sh                             # qwen3-vl:8b for descriptions and chat
./setup-vlm.sh qwen3-vl:4b qwen3-vl:32b    # or two: small for descriptions, large for chat
```

The script sets `COMPOSE_PROFILES=vlm` in `.env` (so the service starts with the NVR), downloads
the models, checks that each one answers, and prints the `genai` block for `config/config.yml`.
Add the block, then `docker compose restart blackstar-nvr`. The same settings are under
**Settings → Generative AI** in the web UI. With two models, both stay loaded
(`OLLAMA_MAX_LOADED_MODELS=2`), so their GPU memory adds up.

To search the descriptions in Explore, also enable semantic search (Settings → Enrichments;
its models are a one-off download of about 350 MB).

---

## Configuration reference (Black Star options)

Under `face_recognition:` in `config.yml` (all can also be set in Settings → Face recognition):

| Option | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Turn face recognition on. |
| `model` | not set | Face model: `auraface`, `arcface`, `sface`, `facenet` or `custom`. See [Choosing a face model](#choosing-a-face-model). When not set, `model_size` decides. |
| `custom_model_path` | not set | ONNX file used when `model: custom`. |
| `model_size` | `small` | Older setting, used only when `model` is not set: `large` = ArcFace, `small` = FaceNet. |
| `recognition_threshold` | `0.9` | Minimum score to show a name. Lower = more matches, more mistakes. |
| `unknown_score` | `0.8` | Similarity used to group unknown faces into one incident. |
| `min_area` | `750` | Minimum face size (pixels²) to process. |

Under `face_recognition.unauthorized_alerts:`:

| Option | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Turn unauthorized-person alerts on. |
| `min_unknown_faces` | `3` | Clear unknown face captures before a person is flagged (1–12). |
| `cooldown` | `60` | Seconds between notifications per camera (the person is still labelled and tracked). |
| `sub_label` | `Unauthorized` | Label shown on unknown people. |
| `snapshot_interval` | `10` | Seconds between tracking photos of a flagged person (0 = off). |
| `link_window` | `30` | Minutes in which sightings on other cameras join the same incident. |
| `retain_days` | `14` | Days to keep incidents, face crops and tracking photos (checked hourly). Incidents marked **Keep** stay. |
| `webhook_url` | – | URL that receives a JSON POST (with base64 face JPEG) per alert. |
| `ntfy_url` | – | ntfy topic URL, e.g. `http://ntfy/security-alerts`. |
| `ntfy_token` | – | ntfy access token, normally `"{FRIGATE_NTFY_TOKEN}"`. |
| `ntfy_priority` | `5` | ntfy priority 1–5 (5 = max: long vibration, pop-over on Android). |
| `public_url` | – | NVR address used for the "Open incident" link in alerts. |

Under `face_recognition.liveness:` (see [Liveness check](#liveness-check)):

| Option | Default | Meaning |
|---|---|---|
| `mode` | `off` | `off`, `monitor` (log scores only), `warn` (alert on a possible photo or screen) or `block` (also hold back the name until the face passes). |
| `threshold` | `0.5` | Average real-face score below which a face counts as a possible photo or screen. |
| `min_frames` | `3` | Face captures averaged before deciding (1–10). |

Webhook / MQTT payload (`unauthorized_person`):

```json
{
  "type": "unauthorized_person", "id": "<event id>", "camera": "entrance",
  "timestamp": 1765283400.1, "reason": "unknown | expired | not_yet_valid",
  "name": "Jane Doe or null", "label": "Unauthorized", "score": 0.42,
  "unknown_faces": 3, "incident_id": "1765283400-a1b2c3",
  "incident_cameras": ["entrance"], "image": "clips/unauthorized/<incident>/face-<id>.webp",
  "image_jpeg_base64": "<webhook only>"
}
```

Black Star API (under `https://<server>:8971/api/`):

- Every user, for the cameras they may see: `GET /unauthorized/incidents` (`?view=open`, `handled` or
  `kept`), `GET /unauthorized/incidents/{id}`, `PUT /unauthorized/incidents/{id}/status`,
  `POST /unauthorized/incidents/{id}/notes`, `PUT /unauthorized/incidents/{id}/keep`.
- Admins only: `DELETE /unauthorized/incidents/{id}`, `GET /faces/access`, `PUT /faces/{name}/access`
  (`{"valid_from": unix, "valid_until": unix}`, both `null` = permanent), `GET /audit`,
  `GET /audit/export` (CSV).

---

## Operations: updates, backup, logs

| Task | Command (in `/opt/blackstar`) |
|---|---|
| Status | `docker compose ps` |
| Logs | `docker compose logs -f blackstar-nvr` |
| Restart | `docker compose restart blackstar-nvr` |
| Stop / start | `docker compose down` / `docker compose up -d` |
| Update | See [Updating to a new version](#updating-to-a-new-version) |
| GPU use | `nvidia-smi`, or System → Metrics in the web UI |

### Health alerts (watchdog)

The `watchdog` container checks the system every minute and sends a push to the guards' ntfy
topic when something has been wrong for 3 minutes, and again when it is resolved:

- the NVR not responding (priority 5);
- a camera offline, or a 24/7 camera that has stopped writing recordings (priority 5);
- **face recognition not working** although the cameras are fine: a model or the Face Library is
  not loaded, the model gives errors, or the recognition service has stopped (priority 5);
- the GPU no longer reported;
- the recordings or config disk at 90 % (warning) or 97 % (critical);
- the last backup older than 36 hours (once backups are set up).

Every morning at 08:00 it also sends a short daily report ("Daily check: all OK", or what needs
attention, with cameras online, disk use and the last backup). Set `BLACKSTAR_SITE_NAME`
(prefixes every title), `BLACKSTAR_WATCHDOG_DAILY_REPORT` (`HH:MM`, or `off`) and
`BLACKSTAR_WATCHDOG_DISK_WARN` in `.env`. It uses the same `FRIGATE_NTFY_TOKEN` as the NVR and
reads `config/` and the storage folder read-only. Logs: `docker compose logs -f watchdog`.

Face recognition checks itself every 10 seconds, and once a minute runs the face model on a test
pattern. If the model gives errors twice in a row, the recognition service restarts itself; the
alert is sent only if that does not help. The status bar of the web app shows the same problem.
The check proves that recognition runs, not that it recognises people correctly: that depends on
the cameras and photos (see [Known limitations](#known-limitations)). While **nobody is enrolled**
there are no alerts about unauthorized persons either; the daily report says so.

### Audit log

Menu → **Audit log** (admins only) shows who did what, when, from which IP address, and whether it
was done, denied or failed. Filter by user, type, result and date, or export the result as CSV.

| Type | Recorded |
|---|---|
| Logins | Login (also failed ones) and logout |
| Users | Added, deleted, role or password changed |
| Face Library | Page opened, person or photo added, renamed, moved, deleted, access period changed, search by photo |
| Incidents | List opened, incident viewed, taken on, closed, reopened, note added (without its text), kept or released, deleted |
| Footage | Recording watched, downloaded, exported or deleted; export opened or deleted; name changed on a tracked object |
| System | Settings, cameras and streams changed, camera settings switched (e.g. recording off), restart |
| Audit log | Opened or exported |

- **Not recorded**: live view, camera movement (PTZ), snapshots, thumbnails and motion previews,
  Explore searches, Chat questions, and changes made outside the web app (files on the server, MQTT).
- Watching is stored once per user, camera and hour of footage, and again after a 10-minute break.
- Passwords are never stored. A failed login with a user name that does not exist is stored without
  the name, because people sometimes type their password there. Changed settings are listed by name,
  without their values.
- Nobody can change or delete entries in the web app. Someone with root access to the server can
  still edit the database, so export the log regularly if you need proof against that.
- Give every person their own account; a shared account makes the log useless.
- Entries are kept for 365 days. Change `BLACKSTAR_AUDIT_DAYS` in `.env` (`0` = forever), then run
  `docker compose up -d`. The log is part of the database, so backups include it, and restoring a
  backup also takes the log back to that day.
- On Docker Desktop (Windows) the IP address is Docker's own, not the visitor's.

### Backups

Everything except video is backed up into one encrypted file (AES-256):
`config/` (settings, the database with events, users and the audit log, access periods), `.env`, `ntfy/` (guard
accounts) and, from the storage folder, `clips/faces/` (Face Library) and `clips/unauthorized/`
(incidents). Recordings are not backed up; size the RAID for the retention period instead. The
models (`config/model_cache/`) are not included; `./build.sh --models-only` downloads them again.

```bash
cd /opt/blackstar
sudo ./backup.sh                  # one backup now (the NVR keeps running)
sudo ./backup.sh --install-timer  # every night at 02:30 (systemd timer)
./restore.sh --check backups/blackstar-backup-<date>.tar.gz.enc   # test a backup, change nothing
sudo ./restore.sh backups/blackstar-backup-<date>.tar.gz.enc      # restore
```

- The first run creates `backup.key`. **Without this key no backup can be restored.** Keep a
  copy away from the server (password manager or safe), not only next to the backups.
- `.env`: `BACKUP_DIR` (default `./backups`; better a NAS or a second disk), `BACKUP_KEEP`
  (default 14 backups) and `BACKUP_KEY_FILE`.
- A restore stops the containers, moves the current files aside as `*.before-restore-<time>`
  (nothing is deleted), unpacks the backup and starts everything again.
- On a replacement server: build or load the same version, copy `deploy/` to the site folder,
  mount the recordings disk at the same path as before, add `backup.key` and the backup file,
  then run `sudo ./restore.sh <file>`. It brings `.env` back too, so don't create one.
- Test a restore with `--check` after installation and every few months.

---

## Security and privacy

- Change the `admin` password on first login; create **viewer** accounts for guards, restricted
  to their cameras. Only admins can open the Face Library. Guards see and handle the incidents of the
  cameras they can access, with their photos.
- **Sign-in attempts** are limited to 5 a minute and 20 an hour per IP address, successful ones
  included. The starter configuration sets this with `auth.failed_login_rate_limit`; an existing
  `config.yml` needs the line added, then a restart. Users behind one address share the limit:
  behind a reverse proxy, list the proxy under `auth.trusted_proxies`. If the
  [audit log](#audit-log) shows the same IP address for everybody (possible with Docker Desktop on
  Windows), raise the limit so that one person's mistakes don't block the others.
- **Your own TLS certificate**: mount `fullchain.pem` and `privkey.pem` at
  `/etc/letsencrypt/live/frigate/` in `docker-compose.yml`; otherwise a self-signed certificate is used.
- Never publish port 5000. Keep 8971 on the LAN or behind a VPN.
- `.env` holds secrets: `chmod 600 .env`; `deploy/.gitignore` keeps it out of git.
- The ntfy server denies all access by default; only the `guards` and `blackstar-nvr` accounts
  can read or post.
- **Biometric data**: face photos and embeddings are personal data under most privacy laws.
  Before go-live: get the legal basis or consent for enrolment, put up CCTV and face-recognition
  signage, set `retain_days` and recording retention to the customer's policy, and delete people
  from the Face Library when they leave. All face data stays on the server.
- **No calls home**: the update check (`telemetry.version_check`) is off by default. The only
  outbound connections are first-start model downloads and, if set, the alert webhook and the
  iPhone push relay.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Container restarts; log says `Invalid substitution` or `KeyError: 'FRIGATE_...'` | A `{FRIGATE_...}` placeholder in `config.yml` is missing or empty in `.env`. |
| Sign-in says "Exceeded rate limit" | Too many attempts from that address: wait a minute, or up to an hour after 20 attempts. `docker compose restart blackstar-nvr` clears it at once ([details](#security-and-privacy)). |
| `Bus error` in the log | Increase `BLACKSTAR_SHM_SIZE` (see sizing). |
| Camera shows "No frames" | Test the URL with `ffprobe rtsp://...`; check credentials and that the server reaches the camera. |
| `could not select device driver "nvidia"` | NVIDIA Container Toolkit not installed or configured ([Linux setup](#linux-setup-ubuntu), step 2). |
| "Face recognition is not working" (status bar or phone alert) | `docker compose logs blackstar-nvr \| grep -i "face recognition"` shows the reason. Usual causes: a missing file in `config/model_cache/facedet`, too little GPU memory (`nvidia-smi`) or a changed NVIDIA driver (restart the server). |
| Faces never recognised | Face too small (move the camera closer or zoom in), backlight, or enrolled with too few angles: re-run the guided scan. |
| Too many "Unauthorized" alerts | Raise `min_unknown_faces`, make sure staff are enrolled with the guided scan, or lower `recognition_threshold` slightly (e.g. 0.85). |
| No phone notification | `docker logs blackstar-nvr \| grep ntfy`; check `FRIGATE_NTFY_TOKEN`, that the phone reaches `NTFY_BASE_URL`, and the subscription to `security-alerts`. |
| Guided scan says the face model is not downloaded | Enable face recognition, restart, and wait for the model download (needs internet once). |

---

## Building from source and running the tests

`./build.sh` runs all of the checks below in pinned containers. To run them one at a time:

```sh
# Web UI: type check, lint, unit tests (pinned Node container, no local Node.js needed)
docker build -f Dockerfile.blackstar --target web-test .

# Python unit tests inside the built image
docker run --rm --workdir=/opt/frigate --entrypoint= \
  -v "$PWD/frigate/test:/opt/frigate/frigate/test:ro" -v "$PWD/migrations:/opt/frigate/migrations:ro" \
  blackstar-nvr:0.18.3 python3 -u -m unittest

# Black Star features only
docker run --rm --workdir=/opt/frigate --entrypoint= -v "$PWD/frigate/test:/opt/frigate/frigate/test:ro" \
  blackstar-nvr:0.18.3 python3 -m unittest frigate.test.test_blackstar_unauthorized

# Python lint and format (ruff, version pinned in docker/main/requirements-dev.txt)
ruff check frigate && ruff format --check frigate
```

For UI development with live reload, install Node.js 20 and run `npm ci && npm run dev` in `web/`.

`tools/blackstar/` holds the scripts that apply the Black Star brand assets and product name;
re-run them after merging a newer upstream release.

---

## Known limitations

- **Face model licence**: the ArcFace model (InsightFace weights) is licensed for non-commercial
  research only. Client installations should use `model: auraface` (Apache 2.0) unless a
  commercial InsightFace licence has been bought. See [Choosing a face model](#choosing-a-face-model)
  and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Accuracy has not been measured**: recognition rates depend on camera placement, light
  and enrolment quality. Validate on site in a pilot, and do not quote accuracy figures until then.
- Face recognition is designed for libraries of tens to a few hundred people. It is not a
  large-watchlist (10,000+) identification system.
- Recognition needs a visible face. People wearing masks, hoods or helmets, or walking past with
  their back to the camera, are not identified and are not flagged.
- The face models download on first start (internet needed once, or copy the model cache).
- **Languages**: the web app offers English and Arabic (menu → Languages). Live, Review, Explore,
  Export, Face Library, Security, Audit log, alerts and Chat are fully in Arabic; the Settings and
  configuration pages are still partly in English. The layout stays left-to-right. The Arabic
  text was machine-assisted: have a native speaker review it before handing over.
- **Liveness check**: passive and single-camera; it does not stop masks or high-quality replays
  and has not been validated on site yet. See [Liveness check](#liveness-check).

---

## Licence

**Black Star NVR is proprietary software.** Copyright © 2026 Black Star. All rights reserved.
The Black Star name, logo and artwork, and all Black Star modifications and additions, may not be
copied, modified, distributed, sublicensed or sold except under a written agreement with Black Star.
The software is provided "as is", without warranty. Full text: [LICENSE](LICENSE).

It is built on open-source software, whose licences still apply to those parts:

| Part | Licence | What it means for you |
|---|---|---|
| Frigate 0.18.3 (the base NVR) | MIT | Keep the Frigate copyright and licence notice; nothing else |
| FFmpeg (video decoding, in the image) | GPL v3 | Ship the notice, and provide the FFmpeg source on request |
| go2rtc, nginx, other image components | MIT, BSD and others | Keep their notices |
| NVIDIA CUDA / TensorRT runtime | NVIDIA licence agreements | Redistributable runtime parts; keep NVIDIA's notices |
| ntfy (phone alerts, separate container) | Apache 2.0 / GPL v2 | Pulled by the customer; not part of the image |

**Face models** are downloaded separately and each has its own licence:

| Model | Licence | Commercial use |
|---|---|---|
| AuraFace v1 (`model: auraface`) | Apache 2.0 | Allowed |
| SFace (`model: sface`) | Apache 2.0 | Allowed (training data undocumented) |
| ArcFace (`model: arcface`, or `model_size: large`) | InsightFace: non-commercial research only | **Not allowed** without a commercial InsightFace licence |
| FaceNet (`model: facenet`, or `model_size: small`) | Unverified | Check before commercial use |
| Custom (`model: custom`) | Set by its supplier | The operator's responsibility |
| MiniFASNet liveness models (in the image) | Apache 2.0 (Minivision) | Allowed (keep the notice; training data undocumented) |

See [Choosing a face model](#choosing-a-face-model) for how to pick one.

Every component, its licence text and its obligations are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Keep that file and LICENSE with every copy you
distribute.
