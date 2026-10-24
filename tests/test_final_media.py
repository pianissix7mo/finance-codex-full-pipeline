"""Final media decoding and exact media/timing publication gates."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import validate_final
import publish_finance


class FinalMediaTests(unittest.TestCase):
    def probe(self):
        return {'streams':[{'codec_type':'video','width':1920,'height':1080},
                           {'codec_type':'audio'}],'format':{'duration':'6.0'}}

    def test_correct_streams_require_full_video_decode(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                                                          subprocess.CompletedProcess([],0,'')]) as runner:
            result=validate_final.validate_video_stream(Path('video.mp4'))
        self.assertTrue(result['video_decoded'])
        self.assertEqual(runner.call_count,2)
        self.assertIn('-xerror',runner.call_args.args[0])
        self.assertIn('0:v:0',runner.call_args.args[0])

    def test_wrong_resolution_missing_audio_and_bad_duration_are_rejected(self):
        cases=[]
        for width,height in ((1280,720),(1080,1920)):
            data=self.probe();data['streams'][0].update(width=width,height=height);cases.append(data)
        data=self.probe();data['streams'].pop();cases.append(data)
        data=self.probe();data['streams']=data['streams'][1:];cases.append(data)
        for duration in ('0','nan','inf','-1'):
            data=self.probe();data['format']['duration']=duration;cases.append(data)
        for data in cases:
            with self.subTest(probe=data),patch.object(validate_final,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(data))),self.assertRaises(RuntimeError):
                validate_final.validate_video_stream(Path('video.mp4'))

    def test_decode_failure_is_not_certified_by_successful_ffprobe(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                subprocess.CalledProcessError(1,['ffmpeg'])]),self.assertRaises(subprocess.CalledProcessError):
            validate_final.validate_video_stream(Path('video.mp4'))

    def test_narrated_math_intro_avoids_250ms_silence_false_positive(self):
        import array
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / 'intro.wav'
            samples = array.array('h', [0] * 1920 + [12000] * 6400)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            levels, _ = validate_final.chunk_db_levels(wav)
            # Old check accidentally included voiced audio at 0.12s.
            self.assertGreater(validate_final.speech_hits(levels, 0.0, 0.02, -42), 0)
            self.assertEqual(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)
            # Real speech inside the required quiet interval must still fail.
            samples[0:320] = array.array('h', [12000] * 320)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            self.assertGreater(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)

    def test_narrated_math_final_qa_passes_full_main_after_temp_wav_cleanup(self):
        import array
        import contextlib
        import io
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            movie = root / 'final.mp4'
            movie.write_bytes(b'stub')
            timings = root / 'timing.json'
            timings.write_text(json.dumps({
                'final_duration': 3.0,
                'intro_silence_seconds': 0.12,
                'narrated_reading_segment_id': 'b01',
                'segments': [
                    {'id': 'b01', 'final_start': 0.12, 'final_end': 1.5},
                    {'id': 'b02', 'final_start': 1.5, 'final_end': 3.0},
                ],
            }))
            def fake_decode(unused_video, target):
                samples = array.array('h', [0] * 1920 + [12000] * (48000 - 1920))
                with wave.open(str(target), 'wb') as writer:
                    writer.setnchannels(1)
                    writer.setsampwidth(2)
                    writer.setframerate(16000)
                    writer.writeframes(samples.tobytes())
            stdout = io.StringIO()
            media = {'width': 1920, 'height': 1080,
                     'video_decoded': True, 'audio_present': True, 'duration': 3.0}
            with (patch.object(validate_final, 'validate_video_stream', return_value=media),
                  patch.object(validate_final, 'decode_audio', side_effect=fake_decode),
                  patch.object(validate_final.shutil, 'which', return_value='ffmpeg'),
                  patch.object(sys, 'argv', ['validate_final.py', str(movie), '--timing', str(timings)]),
                  contextlib.redirect_stdout(stdout)):
                self.assertEqual(validate_final.main(), 0)
            receipt = json.loads(stdout.getvalue())
            self.assertEqual(receipt['segments_checked'], 2)
            self.assertEqual(receipt['errors'], [])

    def test_uploader_reuses_only_valid_same_media_and_timing_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);video=base/'final.mp4';video.write_bytes(b'validated')
            timing=base/'timing.json';timing.write_text('{}');receipt=base/'receipt.json'
            data={'ok':True,'errors':[],'sha256':publish_finance.sha256(video),
                  'timing_sha256':publish_finance.sha256(timing),
                  'media':{'video_decoded':True,'audio_present':True,'width':1920,'height':1080}}
            receipt.write_text(json.dumps(data))
            with patch.object(publish_finance.subprocess,'run',side_effect=AssertionError('unnecessary redecode')):
                publish_finance.validate_before_upload(video,timing,receipt)
            for field,value in [('ok',False),('media',{}),('sha256','wrong'),('timing_sha256','wrong'),('errors',['decode failure'])]:
                bad=copy.deepcopy(data);bad[field]=value;receipt.write_text(json.dumps(bad))
                with self.subTest(field=field),self.assertRaises(RuntimeError):publish_finance.validate_before_upload(video,timing,receipt)
            receipt.write_text(json.dumps(data));timing.write_text('{"changed":1}')
            with self.assertRaisesRegex(RuntimeError,'timing bytes'):publish_finance.validate_before_upload(video,timing,receipt)


if __name__=='__main__':unittest.main()
