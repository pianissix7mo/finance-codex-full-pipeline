#!/usr/bin/env python3
"""Decode final.mp4 and bind a validation receipt to final.mp4 + timing SHA256."""
import argparse, hashlib, json, math, shutil, subprocess, sys, tempfile, wave
from pathlib import Path
CHUNK_SECONDS=0.25

def run(cmd): return subprocess.run(cmd,check=True,text=True,capture_output=True)
def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()
def validate_video_stream(video: Path):
    probe=json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(video)]).stdout)
    streams=probe.get('streams',[]); videos=[s for s in streams if s.get('codec_type')=='video']; audios=[s for s in streams if s.get('codec_type')=='audio']
    if len(videos)!=1 or not audios: raise RuntimeError('Final media requires one video stream and an audio stream')
    stream=videos[0]
    if (stream.get('width'),stream.get('height'))!=(1920,1080): raise RuntimeError('Final Finance video must be 1920x1080')
    duration=float(probe.get('format',{}).get('duration',0))
    if not math.isfinite(duration) or duration<=0: raise RuntimeError('Final media duration must be finite and positive')
    run(['ffmpeg','-v','error','-xerror','-i',str(video),'-map','0:v:0','-an','-f','null','-'])
    return {'width':1920,'height':1080,'video_decoded':True,'audio_present':True,'duration':duration}
def decode_audio(video,wav_path): subprocess.run(['ffmpeg','-y','-v','error','-xerror','-i',str(video),'-map','0:a:0','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav_path)],check=True)
def rms_db(samples):
    if not samples: return -120.0
    import array; data=array.array('h'); data.frombytes(samples)
    if not data: return -120.0
    mean_sq=sum(float(x)*float(x) for x in data)/len(data)
    return -120.0 if mean_sq<=0 else 20*math.log10(math.sqrt(mean_sq)/32768.0)
def chunk_db_levels(wav_path,seconds=CHUNK_SECONDS):
    with wave.open(str(wav_path),'rb') as wf:
        rate=wf.getframerate(); frames=max(1,int(rate*seconds)); levels=[]
        while True:
            raw=wf.readframes(frames)
            if not raw: break
            levels.append(rms_db(raw))
        duration=wf.getnframes()/float(rate)
    return levels,duration
def indices_for_window(start,end,total):
    if total<=0 or end<=0:return range(0,0)
    first=max(0,int(math.floor(start/CHUNK_SECONDS)))
    if first>=total:return range(0,0)
    last=min(total,int(math.ceil(end/CHUNK_SECONDS)))
    if last<=first:last=min(total,first+1)
    return range(first,last)
def speech_hits(levels,start,end,threshold): return sum(levels[i]>threshold for i in indices_for_window(start,end,len(levels)))
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('video'); p.add_argument('--timing',required=True); p.add_argument('--receipt'); p.add_argument('--speech-threshold-db',type=float,default=-42.0); a=p.parse_args()
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'): raise RuntimeError('ffmpeg and ffprobe are required')
    video=Path(a.video); timing_path=Path(a.timing)
    if not video.is_file(): raise FileNotFoundError(video)
    if not timing_path.is_file(): raise FileNotFoundError(timing_path)
    timing=json.loads(timing_path.read_text(encoding='utf-8')); segments=timing.get('segments',[])
    if not isinstance(segments,list) or not segments: raise ValueError('timing manifest contains no semantic segments')
    media=validate_video_stream(video); container_duration=media['duration']
    with tempfile.TemporaryDirectory() as tmp:
        wav=Path(tmp)/'decoded.wav'; decode_audio(video,wav); levels,decoded_duration=chunk_db_levels(wav)
    if not levels: raise RuntimeError('Decoded audio is empty')
    threshold=a.speech_threshold_db; errors=[]; expected=float(timing.get('final_duration',0) or 0); intro=float(timing.get('intro_silence_seconds',1.0) or 1.0)
    if abs(container_duration-decoded_duration)>1.0: errors.append('decoded audio duration differs from container duration by more than 1 second')
    if not math.isfinite(expected) or expected<=0: errors.append('expected final voice duration must be finite and positive')
    if expected and abs(decoded_duration-expected)>1.0: errors.append('decoded audio duration differs from final timing by more than 1 second')
    if speech_hits(levels,0,max(0,intro-0.1),threshold): errors.append('audible speech detected inside required opening buffer')
    seen=set(); per=[]; previous=None
    for idx,seg in enumerate(segments):
        seg_id=str(seg.get('id',f'segment-{idx+1}'))
        if seg_id in seen: errors.append(f'duplicate semantic segment id: {seg_id}')
        seen.add(seg_id); start=float(seg.get('final_start',-1)); end=float(seg.get('final_end',-1))
        if not math.isfinite(start) or not math.isfinite(end) or start<0 or end<=start: errors.append(f'invalid final timing for {seg_id}'); continue
        if previous is not None and start<previous-0.05: errors.append(f'segment order/timing overlaps at {seg_id}')
        hits=speech_hits(levels,start,end,threshold); per.append({'id':seg_id,'start':start,'end':end,'speech_windows':hits})
        if hits<1: errors.append(f'no audible speech detected inside semantic segment {seg_id}')
        previous=end
    midpoint=max(1,len(levels)//2); first_hits=sum(x>threshold for x in levels[:midpoint]); second_hits=sum(x>threshold for x in levels[midpoint:])
    if first_hits<1: errors.append('no audible speech detected in first half')
    if second_hits<1: errors.append('no audible speech detected in second half')
    last=segments[-1]; last_end=float(last.get('final_end',0) or 0)
    if last_end>0:
        if speech_hits(levels,float(last['final_start']),last_end,threshold)<1: errors.append('final semantic segment contains no audible speech')
        if decoded_duration+0.25<last_end: errors.append('rendered audio ends before final semantic segment finishes')
    result={'ok':not errors,'media':media,'container_duration':container_duration,'decoded_audio_duration':decoded_duration,
        'expected_final_voice_duration':expected,'intro_silence_seconds':intro,'first_half_speech_windows':first_hits,'second_half_speech_windows':second_hits,
        'segments_checked':len(per),'segment_checks':per,'threshold_db':threshold,'final_mp4_sha256':sha256(video),'timing_sha256':sha256(timing_path),'errors':errors}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result['ok']:
        receipt=Path(a.receipt) if a.receipt else video.with_suffix('.validation.json'); tmp=receipt.with_suffix(receipt.suffix+'.tmp'); tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); tmp.replace(receipt)
    return 0 if result['ok'] else 2
if __name__=='__main__':
    try: raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(exc.stderr or str(exc),file=sys.stderr); raise SystemExit(2)
