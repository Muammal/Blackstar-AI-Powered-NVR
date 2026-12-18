# Liveness (anti-spoofing) models

`minifasnet_v2_2.7.onnx` and `minifasnet_v1se_4.0.onnx` are ONNX exports of the MiniFASNet
weights from [Silent-Face-Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing)
by Minivision (commit `b6d5f04ad78778917853b25c778acef6d5626d15`), Apache License 2.0
(see `LICENSE`; Copyright 2020 Minivision). The weights are unchanged; only the file format
was converted from PyTorch to ONNX.

| File | Source weights (SHA-256) | Input |
|---|---|---|
| `minifasnet_v2_2.7.onnx` | `2.7_80x80_MiniFASNetV2.pth` (`a5eb02e1…99bec0`) | face box ×2.7, 80×80 BGR, 0–255 |
| `minifasnet_v1se_4.0.onnx` | `4_0_0_80x80_MiniFASNetV1SE.pth` (`84ee1d37…2f5990`) | face box ×4.0, 80×80 BGR, 0–255 |

Output: 3 logits; after softmax, index 1 is "real face". The publisher does not document
the training data: validate on site before relying on it.
