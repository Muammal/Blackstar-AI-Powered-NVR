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
| ArcFace face embedding model (`arcface.onnx`, used by `model_size: large`) | downloaded on first start to `/config/model_cache/facedet` | InsightFace pretrained weights: **non-commercial research use only** | **Not cleared for commercial use.** Buy a commercial licence from InsightFace, or replace the model before selling. |
| FaceNet model (`facenet.tflite`, used by `model_size: small`) and the face detector / landmark models | downloaded on first start | see the model's source repository | Verify the licence before commercial distribution. |
| SSDLite MobileNet v2 object detector (OpenVINO) | in the image | Apache 2.0 | Keep this notice. |
| NVIDIA CUDA / TensorRT runtime libraries | in the image | NVIDIA software licence agreements | Redistributable runtime components; keep NVIDIA's notices. |
| go2rtc | in the image | MIT | Keep the notice. |
| nginx | in the image | BSD 2-clause | Keep the notice. |
| ntfy (phone alerts) | separate container, pulled from Docker Hub | Apache 2.0 / GPL v2 (dual) | Not part of the Black Star image; customers pull it themselves. |
