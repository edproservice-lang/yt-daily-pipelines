import asyncio,json,sys,re,difflib
pass
import edge_tts
from faster_whisper import WhisperModel
j=json.load(open('script.json'))
V="en-US-AvaNeural"
chunks=[("intro_title",None)]
import re as _re
texts=[];secof=[]
for si,sec in enumerate(j['sections']):
    sents=_re.split(r'(?<=[.!?])\s+',sec['text'].strip());cur=""
    for x in sents:
        if cur and len((cur+" "+x).split())>40: texts.append(cur);secof.append(si);cur=x
        else: cur=(cur+" "+x).strip()
    texts.append(cur);secof.append(si)
json.dump({"texts":texts,"secof":secof},open("chunks.json","w"))
m=WhisperModel("small",device="cpu",compute_type="float32",cpu_threads=4)
norm=lambda t:re.findall(r"[a-z']+",t.lower().replace("’","'"))
res={}
RESUME=int(sys.argv[1]) if len(sys.argv)>1 else 0
for i,t in enumerate(texts):
    for attempt in range(4):
        f=f"audio/c{i:02d}.mp3"
        import os,time
        if not (attempt==0 and i<RESUME and os.path.exists(f)):
            for net in range(6):
                try:
                    asyncio.run(edge_tts.Communicate(t,V,rate="+7%").save(f)); break
                except Exception as e:
                    print("net retry",i,net,type(e).__name__,flush=True); time.sleep(5*(net+1))
        import subprocess,numpy as np
        a=np.frombuffer(subprocess.run(["ffmpeg","-v","quiet","-i",f,"-f","s16le","-ac","1","-ar","16000","-"],capture_output=True).stdout,np.int16).astype(np.float32)/32768
        segs,_=m.transcribe(a,language="en",word_timestamps=True,condition_on_previous_text=False)
        segs=list(segs)
        tr=" ".join(s.text for s in segs)
        r=difflib.SequenceMatcher(None,norm(t),norm(tr)).ratio()
        print(i,attempt,round(r,3),flush=True)
        if r>0.9: break
    res[i]=[{"s":s.start,"e":s.end,"t":s.text.strip(),"w":[(w.word,w.start,w.end) for w in s.words]} for s in segs]
json.dump(res,open('timings.json','w'))
