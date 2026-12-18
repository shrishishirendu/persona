"""OpenCV frame sampling, moved from backend/main.py with the service split."""

import sys
import types
import unittest
from unittest.mock import patch

from video_frames import extract_video_frames, get_video_duration_seconds


class VideoFrameSamplingTests(unittest.TestCase):
    def test_vp9_style_video_is_sampled_sequentially_without_timestamp_seeks(self):
        class Frame:
            shape = (480, 640, 3)

        class Capture:
            def __init__(self):
                self.read_calls = 0
                self.release_calls = 0

            def isOpened(self):
                return True

            def get(self, prop):
                if prop == fake_cv2.CAP_PROP_FRAME_COUNT:
                    return 30000
                if prop == fake_cv2.CAP_PROP_FPS:
                    return 1000
                if prop == fake_cv2.CAP_PROP_POS_MSEC:
                    return max(0, self.read_calls - 1) * 500
                return 0

            def read(self):
                if self.read_calls >= 61:
                    return False, None
                self.read_calls += 1
                return True, Frame()

            def release(self):
                self.release_calls += 1

        capture = Capture()
        fake_cv2 = types.SimpleNamespace(
            CAP_PROP_FRAME_COUNT=1,
            CAP_PROP_FPS=2,
            CAP_PROP_POS_MSEC=3,
            IMWRITE_JPEG_QUALITY=4,
            VideoCapture=lambda path: capture,
            flip=lambda frame, axis: frame,
            resize=lambda frame, size: frame,
            imencode=lambda extension, frame, options: (True, b"jpeg"),
        )
        with patch.dict(sys.modules, {"cv2": fake_cv2}):
            frames = extract_video_frames("response.webm", num_frames=6)

        self.assertEqual(len(frames), 6)
        self.assertGreater(capture.read_calls, 6)
        self.assertEqual(capture.release_calls, 1)

    def test_unreadable_video_returns_no_frames_and_no_duration(self):
        capture = types.SimpleNamespace(isOpened=lambda: False, release=lambda: None)
        fake_cv2 = types.SimpleNamespace(VideoCapture=lambda path: capture)
        with patch.dict(sys.modules, {"cv2": fake_cv2}):
            self.assertEqual(extract_video_frames("missing.webm"), [])
            self.assertIsNone(get_video_duration_seconds("missing.webm"))


if __name__ == "__main__":
    unittest.main()
