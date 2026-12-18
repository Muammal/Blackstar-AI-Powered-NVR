# Third-Party Notices

Black Star NVR includes open-source software. The notices below are reproduced
as required by the respective licences and must be kept in every copy or
distribution of Black Star NVR.

## Frigate

Black Star NVR is based on Frigate 0.18.3
(<https://github.com/blakeblackshear/frigate>, commit `a19e23a`).
Frigate's source code is used under the MIT License reproduced below.
The Frigate name and logo are trademarks of Frigate, Inc. and are not used to
identify this product.

```
The MIT License

Copyright (c) 2026 Frigate, Inc. (Frigate™)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Other components

Black Star NVR also contains third-party libraries (Python and npm packages,
FFmpeg, go2rtc, nginx and others) and downloads AI model files at runtime.
Each is covered by its own licence, found in the package metadata or the
component's source. Model files in particular may restrict commercial use;
review them before commercial distribution.

Components that need attention when the product is sold or shipped:

| Component | Where | Licence | What it requires |
|-----------|-------|---------|------------------|
| FFmpeg 8 (static build, `--enable-gpl --enable-version3`, includes x264) | in the image, `/usr/lib/ffmpeg` | GPL v3 | Runs as a separate program. Ship this notice and offer the corresponding FFmpeg source (https://ffmpeg.org, build scripts at https://github.com/BtbN/FFmpeg-Builds) on request. |
| ArcFace face embedding model (`arcface.onnx`, `face_recognition.model: arcface`, or `model_size: large` with no model set) | downloaded on first start to `/config/model_cache/facedet` | InsightFace pretrained weights: **non-commercial research use only** | **Not cleared for commercial use.** Buy a commercial licence from InsightFace, or use another model for client installations. |
| AuraFace v1 face embedding model (`auraface.onnx`, `model: auraface`), fal.ai, https://huggingface.co/fal/AuraFace-v1 (revision af6d057) | downloaded when selected, to `/config/model_cache/facedet` | Apache 2.0 | Commercial use allowed. Keep the Apache 2.0 licence and this notice when distributing the file. |
| SFace face embedding model (`sface.onnx`, `model: sface`), OpenCV Zoo, https://huggingface.co/opencv/face_recognition_sface (revision 3d70824) | downloaded when selected | Apache 2.0 | Keep the licence and notice. Training dataset not documented; have it checked before commercial reliance. |
| FaceNet model (`facenet.tflite`, `model: facenet`, or `model_size: small` with no model set) and the face detector / landmark models | downloaded on first start | see the model's source repository | Verify the licence before commercial distribution. |
| MiniFASNet liveness models (`minifasnet_v2_2.7.onnx`, `minifasnet_v1se_4.0.onnx`), Minivision Silent-Face-Anti-Spoofing, https://github.com/minivision-ai/Silent-Face-Anti-Spoofing (commit b6d5f04), Copyright 2020 Minivision | in the image and the source tree, `frigate/data_processing/common/face/liveness_models/` (converted from PyTorch to ONNX, weights unchanged) | Apache 2.0 | Commercial use allowed. Keep the Apache 2.0 licence (`LICENSE` in that folder) and this notice. Training data is not documented by the publisher. |
| Custom face model (`model: custom`, `custom_model_path`) | supplied by the operator | set by its supplier | The operator is responsible for its licence and training data. |
| SSDLite MobileNet v2 object detector (OpenVINO) | in the image | Apache 2.0 | Keep this notice. |
| NVIDIA CUDA / TensorRT runtime libraries | in the image | NVIDIA software licence agreements | Redistributable runtime components; keep NVIDIA's notices. |
| go2rtc | in the image | MIT | Keep the notice. |
| nginx | in the image | BSD 2-clause | Keep the notice. |
| ntfy (phone alerts) | separate container, pulled from Docker Hub | Apache 2.0 / GPL v2 (dual) | Not part of the Black Star image; customers pull it themselves. |

## Screenshot footage

The camera feeds in the README screenshots (`docs/screenshots/`) were drawn from these clips.
They are not part of the software.

Creative Commons Attribution (via YouTube):

- "The City - People walking on the street overhead view" by Jonathan Lang - https://www.youtube.com/watch?v=26F_EcacVPU - Creative Commons Attribution license (reuse allowed) - 38 s
- "People Walking to Office in an Urban City in the Morning. Copyright Free 4K Stock Videos." by Free 4K Stock Footage Library - https://www.youtube.com/watch?v=IGJGr2vhSig - Creative Commons Attribution license (reuse allowed) - 12 s
- "Working in Open Space Office - Free HD Stock Footage (No Copyright)" by Free HD Stock Footage - https://www.youtube.com/watch?v=PEUIqPFXPRg - Creative Commons Attribution license (reuse allowed) - 15 s
- "Walking Through Door | Copyright Free Video Footage" by Copyright Free Video Footage - https://www.youtube.com/watch?v=aM3_ony5T0E - Creative Commons Attribution license (reuse allowed) - 11 s
- "People walking  street crowd no copyright 4k video ultra hd 100% free #4kvideo #4k #street #walking" by Crown Music - https://www.youtube.com/watch?v=tmq-p6gMhew - Creative Commons Attribution license (reuse allowed) - 24 s

Pexels licence (free to use; attribution not required but given):

- 18320892 "Parking Lot" by Oleh Budurov - https://www.pexels.com/video/parking-lot-18320892/
- 4196207 "Drone Shot of a Busy Carpark" by Kelly - https://www.pexels.com/video/drone-shot-of-a-busy-carpark-4196207/
- 4707190 "A Car Stopping in a Parking Lot" by Ricky Esquivel - https://www.pexels.com/video/a-car-stopping-in-a-parking-lot-4707190/
- 7251545 "Couples Entering to the Building" by MART PRODUCTION - https://www.pexels.com/video/couples-entering-to-the-building-7251545/
- 7652287 "A Group of People Walking Outside a Building" by Kindel Media - https://www.pexels.com/video/a-group-of-people-walking-outside-a-building-7652287/
