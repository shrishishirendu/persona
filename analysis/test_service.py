import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main as service

AUTH = {"Authorization": "Bearer test-secret"}
GOOD_KEY = "media/interviews/abc123/0.webm"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"ANALYSIS_SHARED_SECRET": "test-secret"}, clear=False)
        self.env.start()
        self.client = TestClient(service.app)
        self.seen_paths = []

    def tearDown(self):
        self.env.stop()

    def fake_analysis(self, result):
        def work(path, *args, **kwargs):
            self.seen_paths.append(Path(path))
            self.assertTrue(Path(path).is_file())
            return result
        return work

    def test_without_configured_secret_every_endpoint_fails_closed(self):
        with patch.dict(os.environ, {"ANALYSIS_SHARED_SECRET": ""}, clear=False):
            for method, path in [("get", "/v1/status"), ("post", "/v1/head-pose"),
                                 ("post", "/v1/speakers"), ("post", "/v1/probe")]:
                response = getattr(self.client, method)(path, headers=AUTH)
                self.assertEqual(response.status_code, 503, path)

    def test_missing_or_wrong_secret_is_rejected(self):
        self.assertEqual(self.client.post("/v1/head-pose").status_code, 401)
        wrong = self.client.post("/v1/head-pose", headers={"Authorization": "Bearer nope"})
        self.assertEqual(wrong.status_code, 401)

    def test_only_interview_recordings_can_be_fetched_by_key(self):
        for key in [
            "media/candidates/abc123/original.pdf",
            "media/interviews/abc123/../../profiles/x.pdf",
            "media/interviews/not-hex/0.webm",
            "/media/interviews/abc123/0.webm",
            "media/interviews/abc123/0.mp4",
        ]:
            response = self.client.post(
                "/v1/head-pose",
                headers=AUTH,
                json={"storage_backend": "vercel_blob", "storage_key": key},
            )
            self.assertEqual(response.status_code, 400, key)

    def test_non_blob_backends_must_send_bytes(self):
        response = self.client.post(
            "/v1/head-pose", headers=AUTH, json={"storage_backend": "local", "storage_key": GOOD_KEY}
        )
        self.assertEqual(response.status_code, 400)

    def test_raw_bytes_are_analysed_and_the_temp_file_is_removed(self):
        with patch.object(service.recording_observations, "analyze_head_pose",
                          self.fake_analysis({"status": "completed"})):
            response = self.client.post(
                "/v1/head-pose",
                headers={**AUTH, "Content-Type": "application/octet-stream"},
                content=b"webm-bytes",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "completed"})
        self.assertFalse(self.seen_paths[0].exists())

    def test_blob_key_is_downloaded_by_the_service(self):
        downloaded = []

        async def fake_download(key):
            downloaded.append(key)
            descriptor, name = service.tempfile.mkstemp(suffix=".webm")
            os.close(descriptor)
            path = Path(name)
            path.write_bytes(b"blob-bytes")
            return path

        with patch.object(service, "download_blob_to_temp", fake_download), patch.object(
            service.recording_observations, "analyze_speakers",
            self.fake_analysis({"status": "completed", "_timing": {"ffmpeg_seconds": 0.1}}),
        ):
            response = self.client.post(
                "/v1/speakers",
                headers=AUTH,
                json={"storage_backend": "vercel_blob", "storage_key": GOOD_KEY},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(downloaded, [GOOD_KEY])
        self.assertEqual(response.json()["_timing"], {"ffmpeg_seconds": 0.1})
        self.assertFalse(self.seen_paths[0].exists())

    def test_probe_returns_frames_and_duration(self):
        with patch.object(service.video_frames, "extract_video_frames",
                          lambda path, num_frames=6: ["frame"] * num_frames), patch.object(
            service.video_frames, "get_video_duration_seconds", lambda path: 30.0
        ):
            response = self.client.post(
                "/v1/probe?num_frames=3",
                headers={**AUTH, "Content-Type": "application/octet-stream"},
                content=b"webm-bytes",
            )
        self.assertEqual(response.json(), {"frames_b64": ["frame"] * 3, "duration_seconds": 30.0})

    def test_unsupported_content_type_is_rejected(self):
        response = self.client.post(
            "/v1/head-pose", headers={**AUTH, "Content-Type": "text/plain"}, content=b"x"
        )
        self.assertEqual(response.status_code, 415)

    def test_status_reports_schema_version(self):
        response = self.client.get("/v1/status", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["observation_schema_version"],
            service.recording_observations.OBSERVATION_SCHEMA_VERSION,
        )


if __name__ == "__main__":
    unittest.main()
