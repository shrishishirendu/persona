"""Video analysis service (ARCHITECTURE.md D1).

A private Vercel service that holds the heavy video libraries (OpenCV, MediaPipe,
torch, pyannote) so the main API does not ship them. The main API calls it over
HTTP through a Vercel service binding; the binding only grants network access,
so every request must carry the shared secret (ANALYSIS_SHARED_SECRET).

Endpoints (all POST bodies describe one stored interview recording):
  GET  /v1/status       startup/model status for logs
  POST /v1/probe        sampled JPEG frames (base64) + duration
  POST /v1/head-pose    neutral head-orientation observation
  POST /v1/speakers     neutral speaker observation (includes "_timing")

A recording is passed either as JSON {"storage_backend": "vercel_blob",
"storage_key": "media/interviews/<id>/<n>.webm"}, which this service downloads
from private Vercel Blob itself (request bodies are capped at 4.5 MB on Vercel),
or as raw bytes (application/octet-stream) for local development.

Responsible-AI rules are unchanged: only the aggregate observation dictionaries
are returned; no face or voice embeddings leave this process or are stored.
"""

from __future__ import annotations

import asyncio
import hmac
import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

load_dotenv()

import recording_observations  # noqa: E402  (after load_dotenv: reads env at import)
import video_frames  # noqa: E402

VERCEL_BLOB_STORAGE_BACKEND = "vercel_blob"
INTERVIEW_VIDEO_KEY_PREFIX = PurePosixPath("media/interviews")
INTERVIEW_VIDEO_FILENAME = re.compile(r"\d+(?:-[A-Za-z0-9_-]+)?\.webm")
MAX_VIDEO_BYTES = 100 * 1024 * 1024
MAX_FRAMES = 12

app = FastAPI(title="Persona video analysis", docs_url=None, redoc_url=None, openapi_url=None)


def require_shared_secret(request: Request) -> None:
    """Fail closed: without a configured secret the service refuses all work."""
    expected = os.getenv("ANALYSIS_SHARED_SECRET", "")
    if not expected:
        raise HTTPException(503, "Analysis service is not configured")
    header = request.headers.get("authorization", "")
    supplied = header[7:] if header.lower().startswith("bearer ") else ""
    if not supplied or not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Unauthorized")


class StoredRecording(BaseModel):
    storage_backend: str
    storage_key: str


def validate_interview_video_key(storage_key: str) -> str:
    """Only interview recordings may be fetched, never CVs or profiles."""
    try:
        key_path = PurePosixPath(storage_key)
    except (TypeError, ValueError):
        raise HTTPException(400, "Invalid storage key")
    prefix_parts = INTERVIEW_VIDEO_KEY_PREFIX.parts
    if (
        key_path.is_absolute()
        or ".." in key_path.parts
        or key_path.parts[: len(prefix_parts)] != prefix_parts
        or len(key_path.parts) != len(prefix_parts) + 2
        or not re.fullmatch(r"[a-fA-F0-9]+", key_path.parts[-2])
        or not INTERVIEW_VIDEO_FILENAME.fullmatch(key_path.parts[-1])
    ):
        raise HTTPException(400, "Invalid storage key")
    return str(key_path)


async def download_blob_to_temp(storage_key: str) -> Path:
    """Download a private Blob object to a temporary .webm file."""
    from vercel.blob import AsyncBlobClient
    from vercel.blob.errors import BlobNotFoundError

    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temporary:
        temporary_path = Path(temporary.name)
    try:
        async with AsyncBlobClient() as client:
            metadata = await client.head(storage_key)
            if metadata.size and metadata.size > MAX_VIDEO_BYTES:
                raise HTTPException(413, "Recording is too large")
            await client.download_file(
                storage_key,
                temporary_path,
                access="private",
                overwrite=True,
                create_parents=False,
            )
        if temporary_path.stat().st_size != metadata.size:
            raise IOError("Stored object download size did not match its metadata")
        return temporary_path
    except BlobNotFoundError:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(404, "Recording not found")
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


async def write_body_to_temp(request: Request) -> Path:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temporary:
        temporary_path = Path(temporary.name)
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_VIDEO_BYTES:
                temporary.close()
                temporary_path.unlink(missing_ok=True)
                raise HTTPException(413, "Recording is too large")
            temporary.write(chunk)
    if size == 0:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(400, "Empty recording")
    return temporary_path


async def materialize_recording(request: Request) -> Path:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type == "application/octet-stream":
        return await write_body_to_temp(request)
    if content_type == "application/json":
        try:
            body = StoredRecording.model_validate(await request.json())
        except Exception:
            raise HTTPException(422, "Expected storage_backend and storage_key")
        if body.storage_backend != VERCEL_BLOB_STORAGE_BACKEND:
            raise HTTPException(400, "Only vercel_blob recordings can be fetched by key")
        return await download_blob_to_temp(validate_interview_video_key(body.storage_key))
    raise HTTPException(415, "Send JSON with a storage key or raw video bytes")


async def run_on_recording(request: Request, work):
    """Materialize the recording, run blocking analysis off the event loop, clean up."""
    path: Optional[Path] = await materialize_recording(request)
    try:
        return await asyncio.to_thread(work, str(path))
    finally:
        path.unlink(missing_ok=True)


@app.get("/v1/status", dependencies=[Depends(require_shared_secret)])
async def status():
    return {
        "observation_schema_version": recording_observations.OBSERVATION_SCHEMA_VERSION,
        **recording_observations.recording_analysis_startup_status(),
    }


@app.post("/v1/probe", dependencies=[Depends(require_shared_secret)])
async def probe(request: Request, num_frames: int = Query(6, ge=1, le=MAX_FRAMES)):
    def work(path: str) -> dict:
        return {
            "frames_b64": video_frames.extract_video_frames(path, num_frames=num_frames),
            "duration_seconds": video_frames.get_video_duration_seconds(path),
        }

    return await run_on_recording(request, work)


@app.post("/v1/head-pose", dependencies=[Depends(require_shared_secret)])
async def head_pose(request: Request):
    return await run_on_recording(request, recording_observations.analyze_head_pose)


@app.post("/v1/speakers", dependencies=[Depends(require_shared_secret)])
async def speakers(request: Request):
    return await run_on_recording(request, recording_observations.analyze_speakers)
