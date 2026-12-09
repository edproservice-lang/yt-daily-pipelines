import os, json, requests, sys

TOPIC = "Why Does Your Dog Lean on You? (What It Really Means)"
WORD = "LEAN"

p = f"""Write a YouTube narration script for the English faceless channel Curious Canine Facts. Video title: "{TOPIC}".
Audience: ordinary dog owners whose dog leans its whole body against their legs, presses into them on the couch, or rests its weight on them while they stand, sit or pet it.
Rules:
- Total spoken narration 850 to 900 words (about 5 minutes). Friendly, warm, curious tone, speaking directly to the viewer about "your dog".
- Only well-established, accurate, cautious facts about dog behavior (dogs are social animals that like physical contact with the people they are attached to, puppies pressing against their mother and littermates, leaning as a way to be close and feel connected, your touch and scent being comforting, asking for attention or petting, a learned habit because leaning gets scratches and kind words, seeking reassurance in a new or busy place, simply enjoying your warmth, some dogs and bigger breeds lean more than others). Practical, positive tips (enjoying the moment, reading your dog's relaxed body language, rewarding calm leaning with gentle petting, giving extra closeness on busy days). Do not use the words dominance, guarding or territorial, no health problems, hormones, brain chemicals, anxiety disorders. No numbers or statistics at all, no study names, no medical or veterinary claims, no diagnoses, no warnings or downsides, nothing esoteric or spiritual, no other channels.
- Section 1 (hook, 115 to 130 words, count carefully): open IN A LIVED SCENE with the viewer's own dog, for example "You are standing in the kitchen, waiting for the coffee, when your dog walks up, plants itself beside you and slowly lets its whole weight sink against your legs..." Then one sentence saying what this video explains, then immediately the first accurate fact, then a tease that the usual explanation is incomplete.
- Section 2 (call to action, 25 to 40 words, nothing else in it): one short natural line asking viewers to like, share, comment, subscribe to the channel and tap the bell, and to comment the single word {WORD} if their dog leans on them too. The word {WORD} must appear exactly once in this section, written in capitals.
- Sections 3 to 9: the reasons and tips, each 100 to 125 words (count carefully; short sections are not acceptable), each self-contained and interesting on its own (they will also be cut into short clips), none of them mentioning liking, subscribing, commenting or {WORD}. Each of these sections should open with a short punchy sentence about "your dog" that works as a hook on its own.
- Final section (70 to 90 words): warm wrap-up; ask viewers to tell in the comments when their dog leans on them the most, and remind them once more to comment {WORD}. {WORD} appears exactly once here, in capitals. Do not use the lowercase word "lean" anywhere in Sections 2 and 10 except the capitalized {WORD}.
- Narration must be plain spoken prose only: no headings, no stage directions, no brackets, no emojis, no lists, no "[music]", no "Section" words.
Return ONLY JSON: {{"title":"{TOPIC}","description":"SEO description 120-180 words; the first sentence contains the phrase why does my dog lean on me; end with 5 hashtags","tags":["15 search tags"],"sections":[{{"heading":"short chapter heading (2-5 words)","text":"narration","query":"2-3 word stock photo search showing a dog with a person or a dog in a home"}}]}} with exactly 10 sections (1 hook, 1 call to action, 7 reason sections, 1 final)."""

r = requests.post(
    "https://api.groq.com/openai/v1/chat/completions",
    headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
    json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": p}],
          "reasoning_effort": "medium", "max_tokens": 8000, "temperature": 0.6},
    timeout=120,
)
d = r.json()
if "choices" not in d:
    print(d); raise SystemExit(1)
c = d["choices"][0]["message"]["content"]
j = json.loads(c[c.index("{"):c.rindex("}") + 1])
json.dump(j, open("script.json", "w"), indent=1)
print(j["title"], sum(len(s["text"].split()) for s in j["sections"]))
for s in j["sections"]:
    print(len(s["text"].split()), s["heading"], "|", s["query"])
