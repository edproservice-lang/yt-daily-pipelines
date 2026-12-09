import json,subprocess,glob,os
j=json.load(open('script.json'));C=json.load(open('chunks.json'))
texts,secof=C['texts'],C['secof']
dur=[float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f'audio/c{i:02d}.mp3'],capture_output=True,text=True).stdout) for i in range(len(texts))]
starts=[];t=0
for d in dur: starts.append(t); t+=d+0.35
from render import section_windows, plan_segments
total=t
_,secs=section_windows(list(range(len(texts))),total)
segs,_=plan_segments(secs)
used_files=[os.path.basename(s[0]) for s in segs]
for k,p in enumerate(json.load(open('shorts_plan.json'))):
    tt=sum(dur[i]+0.35 for i in p['chunks'])+3
    _,ss=section_windows(p['chunks'],tt); sg,_=plan_segments(ss); used_files+= [os.path.basename(s[0]) for s in sg]
used_files+=['s00_1.jpg']  # thumbnail
man=json.load(open('img/manifest.json'))
seen=[];cred=[]
for f in used_files:
    if f in seen: continue
    seen.append(f); cred.append(man[f]['credit'])
open('img/credits.txt','w').write("Photo credits:\n"+"\n".join(cred)+"\n")
json.dump([man[f]['key'] for f in seen],open('used_keys.json','w'))
def mmss(x): x=int(x); return f"{x//60}:{x%60:02d}"
chap=[];
for si,s in enumerate(j['sections']):
    i0=secof.index(si); chap.append(f"{mmss(starts[i0]) if si else '0:00'} {s['heading']}")
WORD="LEAN"
import re as _re
L=[l for l in open('img/credits.txt').read().splitlines()[1:] if l.strip()]
pb=[];us=[];ov=[]
for l in L:
    m=_re.match(r"Photo by (.+?) on Pixabay",l)
    if m: pb.append(m.group(1)); continue
    m=_re.match(r"Photo by (.+?) on Unsplash",l)
    if m: us.append(m.group(1)); continue
    ov.append(l.replace("Photo by an unknown photographer","Photo").replace(" via Openverse",""))
u=lambda x: ", ".join(dict.fromkeys(x))
compact=("Photo credits:\n"
 +"Pixabay (Pixabay License): "+u(pb)+"\n"
 +"Unsplash (Unsplash License): "+u(us)+"\n"
 +"\n".join(ov))
tags=["why does my dog lean on me","why does my dog lean against me","why does my dog lean on my legs","dog leaning on you meaning","why do dogs lean on people","why does my dog press against me","why does my dog lay against me","dog leaning on owner","signs your dog loves you","dog body language","dog behavior explained","dog behavior","dog affection","curious canine facts","dog facts"]
title="Why Does Your Dog Lean on You? (What It Really Means)"
mu=[l.split('\t')[-1].strip() for l in open('music_used.txt') if l.startswith('long.mp4')]
mname=mu[-1] if mu else ''
CREDITS={"calm-sketch-for-piano.mp3":"Music: Calm Sketch for Piano by Kevin MacLeod, CC0 via FreePD.",
 "sincere-love-ukulele.mp3":"Music: Sincere Love by Monplaisir (Relaxing Ukulele), CC0 via FreePD.",
 "time-gap-ukulele.mp3":"Music: Time Gap by Monplaisir (Relaxing Ukulele), CC0 via FreePD."}
mline=CREDITS.get(mname,"")
desc=("Why does my dog lean on me? Here is what it really means when your dog leans against your legs, presses into you on the couch or rests its whole weight on you.\n"
"Closeness, your comforting scent, asking for attention, reassurance in busy moments, shared warmth, a habit that earns affection, natural leaners, and love you can feel.\n\n"
"Comment LEAN if your dog leans on you too!\n\n"
"Chapters:\n"+"\n".join(chap)+"\n\n"
"#dogbehavior #dogs #doglovers #dogfacts #dogbodylanguage\n\n"
+compact+("\n"+mline if mline else ""))
pinned=("When does your dog lean on you the most: in the kitchen, on the couch, or when guests come over? Tell us below, and comment LEAN if your dog leans on you too!")
plan=json.load(open('shorts_plan.json'))
st=[("Why your dog leans its whole body on you #shorts","That gentle weight against your leg means more than you think. 🐶"),
    ("Your dog leans on you for this reason #shorts","A gentle press against your side is your dog's polite way of asking for you. 🐾"),
    ("Why your dog leans on you when guests come over #shorts","In a busy house, you are your dog's safe anchor. ❤️"),
    ("Your dog leans on you to soak up your warmth #shorts","Why your legs and lap feel like the coziest spot in the house. 🔥"),
    ("Is your dog a natural leaner? #shorts","Some dogs just love full body contact with their people. 🐕")]
shorts=[]
for k,(tt,dd) in enumerate(st):
    d=float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f'short{k+1}.mp4'],capture_output=True,text=True).stdout or 0)
    shorts.append({"file":os.path.abspath(f"short{k+1}.mp4"),"title":tt,"description":f"Full video: LONG_URL\n\n{dd}\n\n#shorts #dogs #dogbehavior #dogfacts","duration_s":round(d,2),"chunks":plan[k]['chunks'],"related_video":"long","visibility":"public"})
L=float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0','long.mp4'],capture_output=True,text=True).stdout or 0)
meta={"long":{"file":os.path.abspath("long.mp4"),"thumb":os.path.abspath("thumb.jpg"),"title":title,"description":desc,"tags":tags,"duration_s":round(L,2),"voice":"en-US-AvaNeural","visibility":"public","language":"en","playlist":"Why Dogs Do That","music":mname},
      "comment_word":WORD,"pinned_comment":pinned,"chapters":chap,"shorts":shorts}
json.dump(meta,open('meta.json','w'),indent=1,ensure_ascii=False)
print(desc); print(len(desc)); print([ (s['title'],s['duration_s']) for s in shorts], L)
