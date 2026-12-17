"""Client for the video analysis service (ARCHITECTURE.md D1).

The heavy video libraries (OpenCV, MediaPipe, torch, pyannote) live in the
separate ``analysis/`` Vercel service. This module is the only place the main API
reaches them. Three modes:

- remote: ``ANALYSIS_SERVICE_URL`` is set (Vercel injects it through the service
  binding in vercel.json). Requests carry ``ANALYSIS_SHARED_SECRET``. Blob
  recordings are passed by storage key and the service downloads them itself;
  local recordings are sent as bytes.
- in_process: no URL and not running on Vercel (local development). The
  ``analysis/`` modules are imported directly; if their packages are not
  installed, the results degrade exactly as they did before the split.
- disabled: on Vercel without a URL. The main function never imports the
  heavy code; observations come back as "failed"/unavailable.

``OBSERVATION_SCHEMA_VERSION`` and ``unavailable_recording_observations`` are
kept here so the main API does not import the analysis module; a test checks
they match ``analysis/recording_observations.py``.
"""

from __future__ import annotations

import asyncio
import copy
import os
import sys
from pathlib import Path
from typing import Optional

import httpx

OBSERVATION_SCHEMA_VERSION = 3
VERCEL_BLOB_STORAGE_BACKEND = "vercel_blob"
ANALYSIS_DIR = Path(__file__).resolve().parent.parent / "analysis"

# Speaker analysis can include a cold model load; stay under the 300 s default
# function limit so the caller can still checkpoint a "failed" observation.
DEFAULT_TIMEOUT_SECONDS = 280.0


class AnalysisUnavailable(RuntimeError):
    """The analysis service or the in-process analysis modules cannot be used."""


class RecordingNotFound(AnalysisUnavailable):
    """The analysis service could not find the stored recording (HTTP 404)."""


def analysis_service_url() -> str:
    return os.getenv("ANALYSIS_SERVICE_URL", "").strip()


def analysis_mode() -> str:
    if analysis_service_url():
        return "remote"
    if os.getenv("VERCEL"):
        return "disabled"
    return "in_process"


def uses_remote_blob_fetch(storage_backend: Optional[str], storage_key: Optional[str]) -> bool:
    """True when the service will fetch the recording itself (no local copy needed)."""
    return (
        analysis_mode() == "remote"
        and storage_backend == VERCEL_BLOB_STORAGE_BACKEND
        and bool(storage_key)
    )


def _timeout_seconds() -> float:
    try:
        return float(os.getenv("ANALYSIS_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS


_in_process_modules = None


def _load_in_process_modules():
    """Import analysis/ modules for local development, once."""
    global _in_process_modules
    if _in_process_modules is None:
        if not ANALYSIS_DIR.is_dir():
            raise AnalysisUnavailable("analysis/ directory not found")
        if str(ANALYSIS_DIR) not in sys.path:
            sys.path.append(str(ANALYSIS_DIR))
        try:
            import recording_observations
            import video_frames
        except ImportError as exc:
            raise AnalysisUnavailable(f"analysis packages not installed: {exc.name}") from exc
        _in_process_modules = (recording_observations, video_frames)
    return _in_process_modules


async def _post(
    operation: str,
    *,
    path: Optional[Path],
    storage_key: Optional[str],
    storage_backend: Optional[str],
    params: Optional[dict] = None,
) -> dict:
    secret = os.getenv("ANALYSIS_SHARED_SECRET", "")
    if not secret:
        raise AnalysisUnavailable("ANALYSIS_SHARED_SECRET is not set")
    url = analysis_service_url().rstrip("/") + f"/v1/{operation}"
    headers = {"Authorization": f"Bearer {secret}"}
    if storage_backend == VERCEL_BLOB_STORAGE_BACKEND and storage_key:
        request_kwargs = {
            "json": {"storage_backend": storage_backend, "storage_key": storage_key}
        }
    else:
        if path is None or not path.is_file():
            raise AnalysisUnavailable("No local recording to send")
        headers["Content-Type"] = "application/octet-stream"
        request_kwargs = {"content": await asyncio.to_thread(path.read_bytes)}
    async with httpx.AsyncClient(timeout=_timeout_seconds()) as http:
        response = await http.post(url, headers=headers, params=params, **request_kwargs)
    if response.status_code == 404:
        raise RecordingNotFound("Stored recording not found by the analysis service")
    response.raise_for_status()
    return response.json()


async def _analyse(
    operation: str,
    local_function_name: str,
    *,
    path: Optional[Path],
    storage_key: Optional[str],
    storage_backend: Optional[str],
) -> dict:
    mode = analysis_mode()
    if mode == "remote":
        return await _post(
            operation, path=path, storage_key=storage_key, storage_backend=storage_backend
        )
    if mode == "disabled":
        raise AnalysisUnavailable("ANALYSIS_SERVICE_URL is not set on this deployment")
    if path is None or not path.is_file():
        raise AnalysisUnavailable("No local recording to analyse")
    recording_observations, _ = _load_in_process_modules()
    function = getattr(recording_observations, local_function_name)
    return await asyncio.to_thread(function, str(path))


async def analyze_head_pose(
    path: Optional[Path],
    *,
    storage_key: Optional[str] = None,
    storage_backend: Optional[str] = None,
) -> dict:
    """Head-orientation observation for one recording. Raises on failure."""
    return await _analyse(
        "head-pose",
        "analyze_head_pose",
        path=path,
        storage_key=storage_key,
        storage_backend=storage_backend,
    )


async def analyze_speakers(
    path: Optional[Path],
    *,
    storage_key: Optional[str] = None,
    storage_backend: Optional[str] = None,
) -> dict:
    """Speaker observation (with "_timing") for one recording. Raises on failure."""
    return await _analyse(
        "speakers",
        "analyze_speakers",
        path=path,
        storage_key=storage_key,
        storage_backend=storage_backend,
    )


async def probe_video(
    path: Optional[Path],
    *,
    storage_key: Optional[str] = None,
    storage_backend: Optional[str] = None,
    num_frames: int = 6,
) -> tuple[list[str], Optional[float]]:
    """Sampled frames and duration. Never raises: ([], None) when unavailable,
    as frame extraction did before the split, so an upload never fails on it."""
    try:
        mode = analysis_mode()
        if mode == "remote":
            result = await _post(
                "probe",
                path=path,
                storage_key=storage_key,
                storage_backend=storage_backend,
                params={"num_frames": num_frames},
            )
            frames = result.get("frames_b64") or []
            duration = result.get("duration_seconds")
            return [frame for frame in frames if isinstance(frame, str)], (
                float(duration) if isinstance(duration, (int, float)) else None
            )
        if mode == "disabled" or path is None or not path.is_file():
            return [], None
        _, video_frames = _load_in_process_modules()

        def work():
            return (
                video_frames.extract_video_frames(str(path), num_frames=num_frames),
                video_frames.get_video_duration_seconds(str(path)),
            )

        return await asyncio.to_thread(work)
    except Exception as exc:
        print(f"[video] analysis probe unavailable error_type={type(exc).__name__}")
        return [], None


def _unavailable_head_orientation() -> dict:
    return {
        "candidate_left_frame": False,
        "candidate_visible": "unknown",
        "downward_frame_count": 0,
        "downward_percent_of_valid_frames": None,
        "face_absent_frame_count": 0,
        "face_absent_percent": None,
        "face_detection_coverage_percent": 0.0,
        "head_observation_intervals": [],
        "longest_downward_interval": None,
        "longest_downward_interval_seconds": None,
        "longest_face_absent_interval": None,
        "longest_face_absent_interval_seconds": None,
        "mainly_toward_screen": "unknown",
        "multiple_faces_detected": None,
        "notes": [],
        "rapid_movement_count": 0,
        "rapid_movement_events": [],
        "sampled_frame_count": 0,
        "sustained_downward_observed": False,
        "valid_face_frame_count": 0,
    }


def _unavailable_speaker_observations() -> dict:
    return {
        "analysis_method": "pyannote_speaker_diarization",
        "candidate_speech_detected": False,
        "detected_speaker_labels": [],
        "estimated_speaker_count": 0,
        "notes": [
            "Diarisation distinguishes acoustically different speech segments; it does not identify a person.",
            "The recording starts after question playback, so the system-generated question voice is excluded.",
        ],
        "overlapping_speech_detected": False,
        "overlapping_speech_intervals": [],
        "overlapping_speech_seconds": 0.0,
        "possible_additional_speaker": False,
        "possible_second_speaker_intervals": [],
        "speaker_analysis_confidence": 0.0,
        "speaker_confidence_label": "low",
        "system_question_audio_included": False,
    }


def unavailable_recording_observations(status: str, reason: str) -> dict:
    """Same persisted shape as analysis/recording_observations.py, without its imports."""
    head = copy.deepcopy(_unavailable_head_orientation())
    head.update(status=status, status_reason=reason)
    speaker = copy.deepcopy(_unavailable_speaker_observations())
    speaker.update(status=status, status_reason=reason)
    return {
        "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
        "head_orientation": head,
        "speaker_observations": speaker,
    }
