import unittest
from unittest.mock import patch

from stages.prepare.run import can_copy_video


class PrepareTimelineTest(unittest.TestCase):
    def test_only_exact_cfr_presentation_timestamps_can_be_copied(self):
        stream = dict(codec_name="h264", pix_fmt="yuv420p", field_order="progressive", width=704, height=1280,
                      avg_frame_rate="25/1", r_frame_rate="25/1", time_base="1/12800", duration_ts=2048,
                      start_pts=0, nb_frames="4")
        with patch("stages.prepare.run.subprocess.check_output", return_value=b"0\n1024\n512\n1536\n"):
            self.assertTrue(can_copy_video("example.mp4", stream, 1280))
            self.assertFalse(can_copy_video("example.mp4", stream, 512))
            self.assertFalse(can_copy_video("example.mp4", {**stream, "side_data_list": [{"rotation": 90}]}, 0))
        with patch("stages.prepare.run.subprocess.check_output", return_value=b"0\n512\n1000\n1536\n"):
            self.assertFalse(can_copy_video("example.mp4", stream, 0))
