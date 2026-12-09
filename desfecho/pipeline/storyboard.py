#!/usr/bin/env python3
"""Storyboard: 1 Gemini text call (TV Receitas key). Numbered script sentences -> ~50 scenes, each anchored to the sentence
where it starts, showing whoever the narration is about at that moment, with fixed character looks. Writes storyboard.json.
Usage: storyboard.py OUTDIR [n_scenes]"""
import json, re, sys, time, urllib.request, urllib.error
from pathlib import Path
out = Path(sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 50
ep = json.loads((out/"episode.json").read_text())
KEY = Path("/home/box/.secrets/gemini_clave_vision_key_alt").read_text().strip()
def sentences(text):
    text = re.sub(r"\s+", " ", text).strip()
    return [p.strip() for p in re.split(r'(?<=[.!?…])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ"“—-])', text) if p.strip()]
S = sentences(ep["script"])
numbered = "\n".join(f"{i}: {s}" for i, s in enumerate(S))
known = json.dumps(ep.get("characters", []), ensure_ascii=False)
PROMPT = f'''Você é diretor de arte de um vídeo narrado (novelinha). Abaixo está o roteiro dividido em frases numeradas (0 a {len(S)-1}).
Crie um storyboard de EXATAMENTE {N} imagens que acompanha a narração trecho a trecho, na ordem.

Regras:
- Cada imagem tem "from": o número da frase onde ela entra (crescente; a primeira é 0; distribua de forma que cada imagem cubra 1 a 3 frases, cobrindo o roteiro todo até a frase {len(S)-1}).
- A imagem mostra exatamente o que a narração está contando naquele trecho: o personagem de quem se fala NAQUELE momento (protagonista, antagonista, colegas, família, chefe, cliente etc.), a ação e a emoção. Não fique só na protagonista.
- Inclua também alguns planos de ambiente/cenário (sem pessoas ou com figurantes de costas) nos momentos de transição.
- "characters": todos os personagens que aparecem nas imagens (os principais e os secundários que a história menciona), cada um com id curto, name (como no roteiro) e "look": aparência FIXA em INGLÊS, máx 15 palavras, formato "Brazilian woman 50, grey hair in a bun, calm face, plain beige cleaning uniform" (nacionalidade+gênero+idade, cabelo, rosto, ROUPA no final). Reaproveite estes personagens já definidos sem mudar o look: {known}
- "shot": em INGLÊS, 12-25 palavras: enquadramento (wide/medium/close-up/over-the-shoulder), local, ação, emoção, luz. Refira-se aos personagens pelo name. Nada de texto, letreiros, telas com escrita, logos. Sem crianças. Sem nudez ou sensualidade.
- "chars": ids dos personagens visíveis (vazio em plano de ambiente). No máximo 2 personagens por imagem.

Saída: APENAS JSON: {{"characters":[{{"id":"A","name":"...","look":"..."}}], "scenes":[{{"from":0,"chars":["A"],"shot":"..."}}]}}

ROTEIRO:
{numbered}'''
body = {"contents": [{"parts": [{"text": PROMPT}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7, "maxOutputTokens": 12000}}
for model in ["gemini-3.5-flash-lite", "gemini-3.8-flash"]:
    for att in range(2):
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
            d = json.load(urllib.request.urlopen(req, timeout=300))
            t = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"]); t = t[t.find("{"): t.rfind("}") + 1]
            sb = json.loads(t)
            sc = sorted(sb["scenes"], key=lambda x: int(x["from"]))
            sc = [x for x in sc if 0 <= int(x["from"]) < len(S)]
            sc[0]["from"] = 0
            ded = []; [ded.append(x) for x in sc if not ded or int(x["from"]) > int(ded[-1]["from"])]
            sb["scenes"] = ded; sb["n_sentences"] = len(S); sb["model"] = model
            (out/"storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=1))
            print(f"OK {model} scenes={len(ded)} chars={[c['name'] for c in sb['characters']]}")
            sys.exit(0)
        except urllib.error.HTTPError as e:
            print(model, e.code, e.read()[:200]); time.sleep(60 if e.code == 429 else 5)
        except Exception as e:
            print(model, type(e).__name__, e); time.sleep(5)
sys.exit("storyboard FAILED")
