import ast
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import analysis_client

ANALYSIS_DIR = Path(__file__).resolve().parent.parent / "analysis"
HEAVY_MODULES = {"cv2", "mediapipe", "torch", "torchaudio", "torchcodec", "pyannote", "recording_observations", "video_frames"}
BLOB_KEY = "media/interviews/abc123/0.webm"


def load_analysis_module():
    """Import analysis/recording_observations.py by path (stdlib + numpy at import time)."""
    spec = importlib.util.spec_from_file_location(
        "analysis_recording_observations_for_drift_check",
        ANALYSIS_DIR / "recording_observations.py",
    )
    module = importlib.util.module_from_spec(spec)
    # @dataclass looks its module up in sys.modules while the class is built.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


class FakeService:
    """Records requests made through httpx and answers with a canned response."""

    def __init__(self, status=200, payload=None):
        self.status = status
        self.payload = payload if payload is not None else {"status": "completed"}
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.payload)

    def client_factory(self):
        real = httpx.AsyncClient
        transport = httpx.MockTransport(self.handler)
        return lambda **kwargs: real(transport=transport, **kwargs)


def remote_env(**extra):
    env = {"ANALYSIS_SERVICE_URL": "http://analysis.internal/", "ANALYSIS_SHARED_SECRET": "s3cret"}
    env.update(extra)
    return patch.dict(os.environ, env, clear=False)


class ContractTests(unittest.TestCase):
    def test_schema_version_and_unavailable_shape_match_the_analysis_service(self):
        module = load_analysis_module()
        self.assertEqual(analysis_client.OBSERVATION_SCHEMA_VERSION, module.OBSERVATION_SCHEMA_VERSION)
        for status, reason in [("no_recording", "No recording."), ("failed", "Analysis failed.")]:
            self.assertEqual(
                analysis_client.unavailable_recording_observations(status, reason),
                module.unavailable_recording_observations(status, reason),
            )

    def test_unavailable_results_are_independent_copies(self):
        first = analysis_client.unavailable_recording_observations("failed", "x")
        first["head_orientation"]["notes"].append("mutated")
        second = analysis_client.unavailable_recording_observations("failed", "x")
        self.assertEqual(second["head_orientation"]["notes"], [])

    def test_main_api_does_not_import_heavy_video_libraries(self):
        tree = ast.parse(Path(__file__).with_name("main.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertFalse(imported & HEAVY_MODULES)

    def test_backend_requirements_exclude_heavy_video_packages(self):
        text = Path(__file__).with_name("requirements.txt").read_text(encoding="utf-8").lower()
        pinned = {line.split("==")[0].strip() for line in text.splitlines() if "==" in line and not line.startswith("#")}
        for package in ["torch", "torchaudio", "torchcodec", "mediapipe", "pyannote-audio",
                        "opencv-contrib-python", "opencv-contrib-python-headless", "imageio-ffmpeg"]:
            self.assertNotIn(package, pinned)


class ModeTests(unittest.TestCase):
    def test_url_selects_remote_mode(self):
        with remote_env():
            self.assertEqual(analysis_client.analysis_mode(), "remote")

    def test_vercel_without_url_is_disabled_not_in_process(self):
        with patch.dict(os.environ, {"VERCEL": "1", "ANALYSIS_SERVICE_URL": ""}, clear=False):
            self.assertEqual(analysis_client.analysis_mode(), "disabled")

    def test_local_without_url_is_in_process(self):
        with patch.dict(os.environ, {"ANALYSIS_SERVICE_URL": ""}, clear=False):
            os.environ.pop("VERCEL", None)
            self.assertEqual(analysis_client.analysis_mode(), "in_process")

    def test_only_remote_blob_recordings_skip_the_local_download(self):
        with remote_env():
            self.assertTrue(analysis_client.uses_remote_blob_fetch("vercel_blob", BLOB_KEY))
            self.assertFalse(analysis_client.uses_remote_blob_fetch("local", BLOB_KEY))
        with patch.dict(os.environ, {"ANALYSIS_SERVICE_URL": ""}, clear=False):
            self.assertFalse(analysis_client.uses_remote_blob_fetch("vercel_blob", BLOB_KEY))


class RemoteModeTests(unittest.TestCase):
    def run_with(self, service, coroutine_factory):
        with patch.object(analysis_client.httpx, "AsyncClient", service.client_factory()):
            return asyncio.run(coroutine_factory())

    def test_blob_recording_is_sent_by_key_with_the_shared_secret(self):
        service = FakeService(payload={"status": "completed", "sampled_frame_count": 4})
        with remote_env():
            result = self.run_with(service, lambda: analysis_client.analyze_head_pose(
                None, storage_key=BLOB_KEY, storage_backend="vercel_blob"))
        request = service.requests[0]
        self.assertEqual(str(request.url), "http://analysis.internal/v1/head-pose")
        self.assertEqual(request.headers["authorization"], "Bearer s3cret")
        self.assertEqual(json.loads(request.content), {"storage_backend": "vercel_blob", "storage_key": BLOB_KEY})
        self.assertEqual(result["sampled_frame_count"], 4)

    def test_local_recording_is_sent_as_bytes(self):
        service = FakeService(payload={"status": "completed", "_timing": {}})
        with tempfile.TemporaryDirectory() as directory:
            recording = Path(directory) / "0.webm"
            recording.write_bytes(b"webm-bytes")
            with remote_env():
                self.run_with(service, lambda: analysis_client.analyze_speakers(
                    recording, storage_key="media/interviews/abc/0.webm", storage_backend="local"))
        request = service.requests[0]
        self.assertTrue(str(request.url).endswith("/v1/speakers"))
        self.assertEqual(request.headers["content-type"], "application/octet-stream")
        self.assertEqual(request.content, b"webm-bytes")

    def test_missing_recording_is_reported_distinctly(self):
        with remote_env():
            with self.assertRaises(analysis_client.RecordingNotFound):
                self.run_with(FakeService(status=404, payload={"detail": "Recording not found"}),
                              lambda: analysis_client.analyze_head_pose(
                                  None, storage_key=BLOB_KEY, storage_backend="vercel_blob"))

    def test_service_errors_raise_so_the_stage_records_failed(self):
        with remote_env():
            with self.assertRaises(httpx.HTTPStatusError):
                self.run_with(FakeService(status=500, payload={}),
                              lambda: analysis_client.analyze_speakers(
                                  None, storage_key=BLOB_KEY, storage_backend="vercel_blob"))

    def test_missing_secret_refuses_to_call(self):
        service = FakeService()
        with remote_env(ANALYSIS_SHARED_SECRET=""):
            with self.assertRaises(analysis_client.AnalysisUnavailable):
                self.run_with(service, lambda: analysis_client.analyze_head_pose(
                    None, storage_key=BLOB_KEY, storage_backend="vercel_blob"))
        self.assertEqual(service.requests, [])

    def test_probe_returns_frames_and_duration(self):
        service = FakeService(payload={"frames_b64": ["a", "b", 3], "duration_seconds": 29.5})
        with remote_env():
            frames, duration = self.run_with(service, lambda: analysis_client.probe_video(
                None, storage_key=BLOB_KEY, storage_backend="vercel_blob", num_frames=6))
        self.assertEqual(frames, ["a", "b"])
        self.assertEqual(duration, 29.5)
        self.assertEqual(service.requests[0].url.params["num_frames"], "6")

    def test_probe_never_raises_so_uploads_cannot_fail_on_analysis(self):
        with remote_env():
            result = self.run_with(FakeService(status=503, payload={}), lambda: analysis_client.probe_video(
                None, storage_key=BLOB_KEY, storage_backend="vercel_blob"))
        self.assertEqual(result, ([], None))


class LocalModesTests(unittest.TestCase):
    def test_disabled_mode_raises_for_observations_and_probe_returns_empty(self):
        with patch.dict(os.environ, {"VERCEL": "1", "ANALYSIS_SERVICE_URL": ""}, clear=False):
            with self.assertRaises(analysis_client.AnalysisUnavailable):
                asyncio.run(analysis_client.analyze_head_pose(Path(__file__)))
            self.assertEqual(asyncio.run(analysis_client.probe_video(Path(__file__))), ([], None))

    def test_in_process_mode_calls_the_analysis_modules_directly(self):
        calls = []

        class FakeObservations:
            @staticmethod
            def analyze_head_pose(path):
                calls.append(("head", path))
                return {"status": "completed"}

        class FakeFrames:
            @staticmethod
            def extract_video_frames(path, num_frames=6):
                calls.append(("frames", path, num_frames))
                return ["f"]

            @staticmethod
            def get_video_duration_seconds(path):
                return 12.0

        recording = Path(__file__)
        with patch.dict(os.environ, {"ANALYSIS_SERVICE_URL": ""}, clear=False), patch.object(
            analysis_client, "_in_process_modules", (FakeObservations, FakeFrames)
        ):
            os.environ.pop("VERCEL", None)
            head = asyncio.run(analysis_client.analyze_head_pose(recording))
            probe = asyncio.run(analysis_client.probe_video(recording, num_frames=3))
        self.assertEqual(head, {"status": "completed"})
        self.assertEqual(probe, (["f"], 12.0))
        self.assertIn(("frames", str(recording), 3), calls)


if __name__ == "__main__":
    unittest.main()
