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


    def test_opening_overflow_rejects_above_speed_cap(self):
        sample=np.ones(18*process_voice.RATE,dtype=np.float32)
        with self.assertRaisesRegex(ValueError,'max 1.15x'):
            process_voice.pad_opening_to_fixed_time(sample,17.3,15,0.12)

    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg required for opening atempo adjustment')
    def test_opening_small_overflow_auto_speeds_only_opening_and_syncs_timing(self):
        rate=process_voice.RATE
        opening_len=round(16.47*rate)
        rest_len=round(2.0*rate)
        opening=np.full(opening_len,0.2,dtype=np.float32)
        rest=np.full(rest_len,0.4,dtype=np.float32)
        combined=np.concatenate([opening,rest])
        padded,silence=process_voice.pad_opening_to_fixed_time(combined,16.47,15,0.12)
        target_samples=round((15-0.12)*rate)
        self.assertGreaterEqual(silence,0.0)
        self.assertEqual(len(padded),target_samples+rest_len)
        self.assertTrue(np.array_equal(padded[target_samples:],rest))

        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            # Freeze speed at 1.100 so b1 is ~15.07s after global atempo (0.19s over 14.88s).
            (base/process_voice.SPEED_STATE_FILENAME).write_text(json.dumps({
                'version':1,'speed':1.1,'speed_range':[1.10,1.12],'mode':process_voice.SPEED_MODE,
            }))
            t0=np.arange(round(16.6*rate))/rate
            t1=np.arange(round(2.2*rate))/rate
            seg0=base/'b1.wav'; seg1=base/'b2.wav'
            process_voice.write_wav(seg0,(0.2*np.sin(2*np.pi*220*t0)).astype(np.float32))
            process_voice.write_wav(seg1,(0.2*np.sin(2*np.pi*330*t1)).astype(np.float32))
            manifest=base/'rendered.json'
            manifest.write_text(json.dumps({'segments':[
                {'id':'b1','scene_id':'scene-001','display_text':'Opening question.','file':str(seg0)},
                {'id':'b2','scene_id':'scene-002','display_text':'Step one.','file':str(seg1)},
            ]}))
            audio=base/'final-voice.m4a'; timing_path=base/'final-timing.json'
            with patch.object(sys,'argv',['process_voice.py',str(manifest),'--out-audio',str(audio),
                '--out-timing',str(timing_path),'--reading-seconds','15','--reading-segment-id','b1']), \
                contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(process_voice.main(),0)
            timing=json.loads(timing_path.read_text())
            b1,b2=timing['segments']
            self.assertEqual(b2['final_start'],15.0)
            self.assertLessEqual(b1['final_end'],15.0)
            # Lesson segment duration stays ~2.0s (2.2s / 1.1), not sped up or shifted late.
            self.assertAlmostEqual(b2['final_end']-b2['final_start'],2.0,delta=0.05)
            self.assertAlmostEqual(timing['final_duration'],b2['final_end'],delta=0.02)
            # Confirm decoded audio duration matches reported final_duration.
            decoded=base/'decoded.wav'
            process_voice.decode_segment(audio,decoded)
            decoded_dur=len(process_voice.read_wav(decoded))/rate
            self.assertAlmostEqual(decoded_dur,timing['final_duration'],delta=0.05)


if __name__=='__main__':unittest.main()
