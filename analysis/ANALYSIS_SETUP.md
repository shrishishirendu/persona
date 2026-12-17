# Video analysis service setup

Head-orientation and speaker observations, plus the frame sampling used for the
GPT-4o visual check, run in this separate `analysis/` service (ARCHITECTURE.md
decision D1). They are optional and score-independent: missing models produce
explicit `model_unavailable` results and never remove transcripts, video
playback or answer scores.

## How the main API reaches this service

- **Vercel:** `vercel.json` declares `analysis` as a private service (no public
  rewrite) and binds it to the backend, which receives its URL as
  `ANALYSIS_SERVICE_URL`. A binding grants network access only, so every request
  also carries `ANALYSIS_SHARED_SECRET` as a Bearer token; the service refuses all
  work while the secret is unset. Set `ANALYSIS_SHARED_SECRET` (and
  `BLOB_READ_WRITE_TOKEN`) as project environment variables.
- **Recordings:** interview videos in Vercel Blob are passed by storage key and
  downloaded by this service (Vercel caps request bodies at 4.5 MB). Only
  `media/interviews/<id>/<n>.webm` keys are accepted. Local recordings are sent
  as bytes.
- **Local development:** leave `ANALYSIS_SERVICE_URL` unset and install this
  service's packages into the backend venv to run analysis in-process, or run
  the service on its own port and point the backend at it:

```bash
cd analysis
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
ANALYSIS_SHARED_SECRET=dev-secret uvicorn main:app --port 8001
python -m pytest -q
# backend/.env: ANALYSIS_SERVICE_URL=http://127.0.0.1:8001  ANALYSIS_SHARED_SECRET=dev-secret
```

The service needs Python 3.12 (pinned in `pyproject.toml`). PyTorch and
pyannote are large; `requirements.txt` pulls CPU wheels via `--find-links`.

Local FFmpeg on `PATH` remains preferred. In production, the platform-specific
`imageio-ffmpeg` wheel supplies a packaged binary when no system executable is
available. The analyzer invokes it only after a recording has been uploaded and
stored. `IMAGEIO_FFMPEG_EXE` may optionally override the packaged executable.

## MediaPipe Face Landmarker

The implementation uses the MediaPipe Tasks Face Landmarker in VIDEO mode. The
official task model at `models/mediapipe/face_landmarker.task` is deliberately
packaged with this service so serverless deployments do not depend on a
developer-machine-only download.

```powershell
New-Item -ItemType Directory -Force .\models\mediapipe
Invoke-WebRequest `
  -Uri "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task" `
  -OutFile ".\models\mediapipe\face_landmarker.task"
```

To override it, set this in `analysis/.env` (resolved from the service or repository root; a `backend/...` value from before the split still works):

```dotenv
FACE_LANDMARKER_MODEL_PATH=analysis/models/mediapipe/face_landmarker.task
```

If the model is replaced, use the same official Google MediaPipe model source
and verify the replacement before deployment.

## pyannote Community-1 diarisation

1. Sign in to Hugging Face.
2. Visit https://huggingface.co/pyannote/speaker-diarization-community-1
   and accept the model access conditions.
3. Create a read-only token at https://huggingface.co/settings/tokens.
4. Store it only in `analysis/.env` (or the Vercel project environment):

```dotenv
HUGGINGFACE_TOKEN=your_server_only_read_token
SPEAKER_DIARIZATION_MODEL=pyannote/speaker-diarization-community-1
SPEAKER_DIARIZATION_DEVICE=cpu
```

The first configured run downloads model weights to the Hugging Face cache.
The token is never returned to or used by the frontend and is not logged.
Community-1 is subject to its Hugging Face access conditions and CC-BY-4.0
model licence. `pyannote.audio` source code is MIT licensed.

The analyzer passes the FFmpeg-normalized PCM samples to pyannote as an
in-memory waveform. This deliberately avoids TorchCodec's shared-FFmpeg DLL
requirement on Windows; no candidate voiceprint or permanent speaker embedding
is created or stored.

Set `SPEAKER_DIARIZATION_DEVICE=cuda` only on a host with a compatible CUDA
PyTorch installation. CPU is the safe Windows default.

## Threshold rationale

All thresholds are centralized in `ObservationConfig` and may be overridden in
`analysis/.env`. Sampling at 2 FPS limits CPU use while retaining half-second
interval boundaries. A 2-second consecutive interval is required for downward
orientation or face absence so brief natural movement is not described as
sustained. Rapid movement defaults to a conservative 40-degree change within
0.75 seconds. At least five clear face frames and 30% face coverage are required
before orientation summaries are reported. Speaker labels must persist for at
least 1.5 seconds, individual segments under 0.5 seconds are discarded, and at
least 2 seconds of speech is required. These are operational starting points,
not validated behavioural or suitability measures, and should be tuned only
against consented recordings representative of the deployment environment.

## Verification

Restart the service after installing packages or changing model configuration.
`GET /v1/status` (with the shared secret) reports only package/model/token
availability states, never token contents. Analyze one stored recording with:

```powershell
.\.venv\Scripts\python.exe analyze_recording.py "media\interviews\<interview-id>\0.webm"
```

The script prints aggregate observations only. It does not print frames,
landmarks, transcripts, speaker embeddings, or tokens.
