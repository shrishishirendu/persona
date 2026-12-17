"""Frame sampling and duration probing for interview recordings (OpenCV).

Moved from backend/main.py with the analysis-service split (ARCHITECTURE.md D1)
so OpenCV ships only with this service. Behaviour is unchanged: failures return
an empty frame list or None rather than raising.
"""

import base64
from typing import Optional

def get_video_duration_seconds(video_path: str) -> Optional[float]:
    """Best-effort video duration from OpenCV metadata."""
    try:
        import cv2
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return None
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        cap.release()
        if total_frames <= 0 or fps <= 0:
            return None
        return round(total_frames / fps, 1)
    except Exception:
        return None


def extract_video_frames(video_path: str, num_frames: int = 6) -> list[str]:
    """
    Extract multiple frames from a video using OpenCV.
    Returns a list of base64-encoded JPEG strings.

    For a 30-second answer, extracts frames at evenly spaced intervals
    giving GPT-4o Vision a temporal view of the candidate's presentation,
    not just a single snapshot.

    Returns empty list if OpenCV is unavailable or video cannot be read.
    """
    cap = None
    try:
        import cv2
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            print("[video] OpenCV could not open the uploaded video")
            return []

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        duration_sec = total_frames / fps

        if total_frames == 0 or duration_sec < 1:
            return []

        # Skip the first 1 second (candidate settling) and last 1 second
        start_sec = min(1.0, duration_sec * 0.1)
        end_sec = max(start_sec + 1, duration_sec - 1.0)

        # Evenly spaced sample points
        sample_times = [
            start_sec + (end_sec - start_sec) * i / (num_frames - 1)
            for i in range(num_frames)
        ] if num_frames > 1 else [duration_sec / 2]

        # Read forward instead of seeking by timestamp. Browser-generated VP9
        # WebMs commonly expose a 1/1000 time base and no average frame rate.
        # OpenCV can decode them sequentially but CAP_PROP_POS_MSEC seeks fail.
        frames_b64 = []
        next_sample_index = 0
        frame_index = 0
        fallback_fps = fps if 1 <= fps <= 240 else 30.0
        while next_sample_index < len(sample_times):
            ret, frame = cap.read()
            if not ret:
                break

            decoded_time = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0) / 1000.0
            timestamp = (
                decoded_time
                if decoded_time > 0 or frame_index == 0
                else frame_index / fallback_fps
            )
            frame_index += 1
            if timestamp + 1e-6 < sample_times[next_sample_index]:
                continue

            # Resize to reduce payload size - 480p is enough for presentation analysis
            h, w = frame.shape[:2]
            if w > 640:
                scale = 640 / w
                frame = cv2.resize(frame, (640, int(h * scale)))

            # Mirror the frame (front camera is typically mirrored)
            frame = cv2.flip(frame, 1)

            # Encode as JPEG
            success, buffer = cv2.imencode(
                ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75]
            )
            if success:
                frames_b64.append(
                    base64.b64encode(buffer).decode("utf-8")
                )
            next_sample_index += 1

        print(f"[video] Extracted {len(frames_b64)} frames from {duration_sec:.1f}s video")
        return frames_b64

    except ImportError:
        print("[video] OpenCV not installed - skipping frame extraction")
        return []
    except Exception as e:
        print(f"[video] Frame extraction error: {e}")
        return []
    finally:
        if cap is not None:
            cap.release()
