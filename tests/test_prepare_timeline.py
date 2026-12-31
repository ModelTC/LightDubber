import shutil
import subprocess
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch

from stages.prepare.run import can_copy_video, run_stage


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

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_analysis_preserves_packet_gap_and_stops_at_last_video_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "gap.mkv"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=s=32x32:r=25:d=1.2", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=16000:duration=1",
                            "-af", "asetpts=PTS+gte(T\\,0.5)*0.5/TB", "-c:a", "pcm_s16le",
                            "-c:v", "libx264", str(source)], check=True)
            result = run_stage(video=source, work_dir=Path(directory) / "work")
            with wave.open(result["analysis_audio"]) as audio:
                self.assertEqual(audio.getnframes(), 19200)
                pcm = array("h", audio.readframes(audio.getnframes()))
                self.assertGreater(max(pcm[3200:6400]), 1000)
                self.assertEqual(max(abs(value) for value in pcm[11200:14400]), 0)
                self.assertGreater(max(pcm[18000:]), 1000)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_timed_mix_keeps_final_frame_when_video_rounds_up(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source.mp4", root / "target.wav"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=s=32x32:r=30", "-frames:v", "32", "-c:v", "libx264", str(source)], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=220:duration=1.08", str(target)], check=True)
            for timed, frames in [(True, 27), (False, 26)]:
                result = run_stage(video=source, work_dir=root / str(timed), video_only=True,
                                   target_audio=target, timed=timed)
                self.assertEqual(int(result["working"]["streams"][0]["nb_frames"]), frames)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_standalone_retains_later_original_audio_for_speaker_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source.mp4", root / "target.wav"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=s=32x32:r=25:d=2", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                            "-af", "volume=enable='lt(t,1)':volume=0", "-c:v", "libx264", str(source)], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=220:duration=0.8", str(target)], check=True)
            result = run_stage(video=source, work_dir=root / "work", video_only=True,
                               target_audio=target, include_source_audio=True)
            self.assertEqual(int(result["working"]["streams"][0]["nb_frames"]), 20)
            with wave.open(result["analysis_audio"]) as audio:
                pcm = array("h", audio.readframes(audio.getnframes()))
                self.assertEqual(len(pcm), 32000)
                self.assertFalse(any(pcm[:12800]))
                self.assertGreater(max(pcm[20000:]), 1000)
