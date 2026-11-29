<p align="center">
  <img alt="Black Star" src="tools/blackstar/blackstar-logo-source.png" width="240">
</p>

# Black Star NVR

AI-powered network video recorder for IP cameras, with local object detection,
24/7 recording and face recognition. Everything runs on-premises; no video or
biometric data leaves the site.

## Features

- Real-time detection of people, vehicles and other objects, on CPU or GPU
- 24/7 and event-based recording with configurable retention
- Face recognition with a face library for enrolling known people
- Low-latency live view (WebRTC and MSE) and RTSP restreaming
- Review timeline, search and export of recordings
- MQTT and HTTP API for integration with other systems

## Deployment

Black Star NVR runs as a Docker container. The image is built on the
NVIDIA TensorRT runtime, so an NVIDIA GPU is recommended.

1. Build the web UI (Node.js 20+):

   ```sh
   cd web
   npm ci
   npm run build
   mv dist/BASE_PATH/monacoeditorwork/* dist/assets/ && rm -rf dist/BASE_PATH
   ```

2. Build the image from the repository root:

   ```sh
   docker build -f Dockerfile.blackstar -t blackstar-nvr:0.18.3 .
   ```

3. Run it with Docker Compose, mounting a config folder and a storage folder,
   with ports `8971` (web UI) and `8554`/`8555` (streaming) published. The admin
   password is printed in the container log on first start.

## Rebranding tools

`tools/blackstar/` holds the scripts that apply the Black Star brand assets and
product name. Re-run them after merging a newer upstream release.

## Licence

Copyright © 2026 Black Star. All rights reserved. See [LICENSE](LICENSE).

Black Star NVR includes open-source software, including Frigate (MIT License).
See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
