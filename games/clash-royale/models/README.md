# Models used by the AI noise filter (`denoise.py`)

| File | Model | Source | Licence |
|---|---|---|---|
| `dtln_model_1.onnx`, `dtln_model_2.onnx` | DTLN: Dual-signal Transformation LSTM Network for real-time noise suppression (N. L. Westhausen, B. T. Meyer, Interspeech 2020) | https://github.com/breizhn/DTLN | MIT, © 2020 Nils L. Westhausen |
| `silero_vad.onnx` | Silero VAD v5 voice activity detector | https://github.com/snakers4/silero-vad | MIT, © 2020-present Silero Team |

Both run on the CPU with onnxruntime. The whole filter costs about 0.13 s of CPU per second of audio and adds about 60 ms of delay.
