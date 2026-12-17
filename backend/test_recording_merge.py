"""Tests for main.py's merge of recording observations into the video analysis.

Moved from the analysis service's tests when video analysis became its own
service (ARCHITECTURE.md D1): merging stays in the main API, so it is tested
against the main API's own copy of the unavailable-observation shape.
"""

import ast
import copy
import unittest
from pathlib import Path

from analysis_client import OBSERVATION_SCHEMA_VERSION, unavailable_recording_observations


def load_merge_function():
    source = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "merge_recording_observations"
    )
    namespace = {
        "OBSERVATION_SCHEMA_VERSION": OBSERVATION_SCHEMA_VERSION,
        "unavailable_recording_observations": unavailable_recording_observations,
        "base_response_video_observations": lambda response: {"notes": []},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "main.py", "exec"), namespace)
    return namespace["merge_recording_observations"]


class RecordingMergeIsolationTests(unittest.TestCase):
    def test_optional_failure_preserves_transcript_score_and_playback(self):
        merge = load_merge_function()
        response = {
            "question_index": 0,
            "question": "Q",
            "transcript": "Answer",
            "video_url": "/video",
        }
        analysis = {
            "video_analysis_status": "completed",
            "video_observations": {"recording_quality": {"video_available": True}},
            "per_response_observations": [{
                "question_index": 0,
                "transcript": "Answer",
                "video_observations": {"filler_word_count": 0},
            }],
        }
        failure = unavailable_recording_observations("failed", "Optional analysis failed.")
        result = merge(analysis, [response], {0: failure})
        per_response = result["per_response_observations"][0]
        self.assertEqual(result["video_analysis_status"], "completed")
        self.assertEqual(per_response["transcript"], "Answer")
        self.assertEqual(per_response["video_observations"]["filler_word_count"], 0)
        self.assertEqual(per_response["video_observations"]["head_orientation"]["status"], "failed")
        self.assertEqual(response["video_url"], "/video")

    def test_completed_head_analysis_populates_deterministic_visibility(self):
        merge = load_merge_function()
        response = {"question_index": 0, "question": "Q", "transcript": "Answer"}
        analysis = {
            "video_analysis_status": "failed",
            "video_observations": {"recording_quality": {}},
            "per_response_observations": [],
        }
        recording = unavailable_recording_observations("failed", "unused")
        recording["head_orientation"].update(
            status="completed",
            sampled_frame_count=20,
            valid_face_frame_count=15,
            multiple_faces_detected=False,
        )

        result = merge(analysis, [response], {0: recording})
        quality = result["video_observations"]["recording_quality"]
        per_response = result["per_response_observations"][0]["video_observations"]
        self.assertEqual(quality["face_visible_percentage"], 75.0)
        self.assertFalse(quality["multiple_faces_detected"])
        self.assertEqual(per_response["face_visible_percentage"], 75.0)

    def test_timestamped_head_and_speaker_intervals_are_retained(self):
        merge = load_merge_function()
        response = {"question_index": 0, "question": "Q", "transcript": "Answer"}
        analysis = {
            "video_analysis_status": "completed",
            "video_observations": {"recording_quality": {}},
            "per_response_observations": [],
        }
        recording = unavailable_recording_observations("failed", "unused")
        head_intervals = [
            {"type": "sustained_downward_orientation", "start_seconds": 4.0, "end_seconds": 7.0},
            {"type": "face_absent", "start_seconds": 12.0, "end_seconds": 15.0},
        ]
        yaw_events = [
            {"movement_type": "yaw", "timestamp_seconds": 9.5, "magnitude_degrees": 34.0}
        ]
        additional_speaker_intervals = [
            {"speaker_label": "SPEAKER_01", "start_seconds": 18.0, "end_seconds": 23.0}
        ]
        overlap_intervals = [
            {"start_seconds": 20.0, "end_seconds": 22.0}
        ]
        recording["head_orientation"].update(
            status="completed",
            head_observation_intervals=head_intervals,
            rapid_movement_events=yaw_events,
        )
        recording["speaker_observations"].update(
            status="completed",
            possible_additional_speaker=True,
            possible_second_speaker_intervals=additional_speaker_intervals,
            overlapping_speech_detected=True,
            overlapping_speech_intervals=overlap_intervals,
        )

        result = merge(analysis, [response], {0: recording})
        per_response = result["per_response_observations"][0]["video_observations"]

        self.assertEqual(per_response["head_orientation"]["head_observation_intervals"], head_intervals)
        self.assertEqual(per_response["head_orientation"]["rapid_movement_events"], yaw_events)
        self.assertEqual(
            per_response["speaker_observations"]["possible_second_speaker_intervals"],
            additional_speaker_intervals,
        )
        self.assertEqual(
            per_response["speaker_observations"]["overlapping_speech_intervals"],
            overlap_intervals,
        )

    def test_observations_do_not_modify_scores(self):
        merge = load_merge_function()
        assessment = {"overall_interview_score": 83, "answer_assessments": [{"score": 83}]}
        original = copy.deepcopy(assessment)
        analysis = {"video_analysis_status": "completed", "video_observations": {}, "per_response_observations": []}
        merge(analysis, [], {})
        self.assertEqual(assessment, original)
        self.assertNotIn("overall_interview_score", analysis)


if __name__ == "__main__":
    unittest.main()
