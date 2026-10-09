"""Audio equivalence and ordering under independent parallel ffmpeg cleanup."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import process_voice


class ParallelVoiceTests(unittest.TestCase):
    def test_out_of_order_completion_preserves_segment_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            first_started=threading.Event(); second_finished=threading.Event()
            def clean(src,dst):
                if src.name=='first':
                    first_started.set()
                    self.assertTrue(second_finished.wait(5))
                else:
                    self.assertTrue(first_started.wait(5))
                    second_finished.set()
                dst.write_text(src.name)
            with patch.object(process_voice,'decode_segment',side_effect=clean):
                paths=process_voice.clean_segments([{'file':'first'},{'file':'second'}],Path(tmp),2)
            self.assertEqual([p.read_text() for p in paths],['first','second'])

    def test_cleanup_failure_propagates_before_concat(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(process_voice,'decode_segment',side_effect=RuntimeError('ffmpeg failed')):
            with self.assertRaisesRegex(RuntimeError,'ffmpeg failed'):
                process_voice.clean_segments([{'file':'bad'}],Path(tmp),2)

    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg required for audio equivalence')
    def test_real_serial_and_parallel_audio_and_final_timing_are_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);segments=[]
            for i,hz in enumerate((220,330,440,550)):
                path=base/f'input-{i}.wav'
                t=np.arange(int(process_voice.RATE*0.35))/process_voice.RATE
                audio=(0.15*np.sin(2*np.pi*hz*t)).astype(np.float32)
                process_voice.write_wav(path,audio)
                segments.append({'id':f's{i}','scene_id':'scene-001','display_text':f'beat {i}','file':str(path)})
            serial=base/'serial';parallel=base/'parallel';serial.mkdir();parallel.mkdir()
            one=process_voice.clean_segments(segments,serial,1)
            many=process_voice.clean_segments(segments,parallel,4)
            for a,b in zip(one,many):self.assertEqual(a.read_bytes(),b.read_bytes())
            manifest=base/'rendered.json';manifest.write_text(json.dumps({'segments':segments}))
            results=[]
            for workers in (1,4):
                audio=base/f'voice-{workers}.m4a'; timing=base/f'timing-{workers}.json'
                with patch.object(sys,'argv',['process_voice.py',str(manifest),'--out-audio',str(audio),
                    '--out-timing',str(timing),'--workers',str(workers)]),contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(process_voice.main(),0)
                results.append((audio.read_bytes(),timing.read_bytes()))
            self.assertEqual(results[0],results[1])
            timing=json.loads(results[0][1])
            self.assertGreaterEqual(timing['speed'],process_voice.SPEED_MIN)
            self.assertLessEqual(timing['speed'],process_voice.SPEED_MAX)
            self.assertEqual(timing['speed_range'],[process_voice.SPEED_MIN,process_voice.SPEED_MAX])
            self.assertEqual(timing['speed_mode'],process_voice.SPEED_MODE)
            speed_state=json.loads((base/process_voice.SPEED_STATE_FILENAME).read_text())
            self.assertEqual(speed_state['speed'],timing['speed'])
            self.assertEqual(speed_state['mode'],process_voice.SPEED_MODE)
            self.assertEqual(timing['intro_silence_seconds'],1.0)

    def test_per_video_speed_is_persisted_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            timing=Path(tmp)/'final-timing.json'
            first,state,source=process_voice.resolve_voice_speed(timing)
            second,state2,source2=process_voice.resolve_voice_speed(timing)
            self.assertGreaterEqual(first,process_voice.SPEED_MIN)
            self.assertLessEqual(first,process_voice.SPEED_MAX)
            self.assertEqual(first,round(first,3))
            self.assertEqual(second,first)
            self.assertEqual(state2,state)
            self.assertEqual(source,'random')
            self.assertEqual(source2,'persisted')
            payload=json.loads(state.read_text())
            self.assertEqual(payload['speed'],first)
            self.assertEqual(payload['speed_range'],[process_voice.SPEED_MIN,process_voice.SPEED_MAX])
            self.assertEqual(payload['mode'],process_voice.SPEED_MODE)


if __name__=='__main__':unittest.main()
