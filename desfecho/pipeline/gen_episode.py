#!/usr/bin/env python3
"""One Gemini text call -> episode.json (title, description, tags, script, characters, scenes, cta_word).
Uses ONLY the TV Receitas key (gemini_clave_vision_key_alt). Usage: gen_episode.py OUTDIR [theme]"""
import json, os, re, sys, time, urllib.request, urllib.error
from pathlib import Path
KEY = Path("/home/box/.secrets/gemini_clave_vision_key_alt").read_text().strip()
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
theme = sys.argv[2] if len(sys.argv) > 2 else (
 "invente você um tema novo dentro do gênero: alguém arrogante e poderoso humilha em público uma pessoa simples e trabalhadora; "
 "a pessoa humilhada tem uma identidade/posição escondida que é revelada no final, com justiça e dignidade. "
 "NÃO use hotel nem gerente de hotel (já usamos). Escolha outro cenário (ex.: concessionária de carros, joalheria, banco, restaurante fino, companhia aérea, hospital particular, loja de grife, construtora).")

titles_file = os.environ.get("DESFECHO_TITLES_FILE")
titles_extra = ""
if titles_file and Path(titles_file).exists():
    lines = [l.strip() for l in Path(titles_file).read_text(encoding="utf-8").splitlines() if l.strip()]
    if lines:
        last40 = lines[-40:]
        titles_extra = f"\nTítulos já usados (NÃO repita o mesmo cenário, profissão ou reviravolta): " + " | ".join(last40)

PROMPT = f'''Você é roteirista de novelinhas narradas para o canal brasileiro de YouTube "O Desfecho Inesperado".
Gere UMA história ORIGINAL em português do Brasil. Não copie dorama, filme, livro ou história famosa. Invente nomes e detalhes próprios.

Regras editoriais obrigatórias:
- Sem insinuação sexual, sem romance explícito, sem adultério
- Sem crianças como gancho, vítima, virada ou personagem; todos os personagens são adultos
- Sem conteúdo esotérico, místico, horóscopo, espiritismo ou ocultismo
- Título limpo, só português, sem typo, gancho forte no estilo "Milionário Humilhou uma Mulher Simples... Sem Imaginar Quem Ela Era!"
- Tom dramático e emocional, humilhação pública, virada e justiça no final
- Narração em terceira pessoa, fluida, para ler em voz alta. Sem rubricas, colchetes ou nomes de locutor.

Tema: {theme}{titles_extra}

"script": OBRIGATORIAMENTE entre 1700 e 2100 palavras (cerca de 11 a 14 minutos narrados; mínimo absoluto 1600 palavras). Desenvolva bem os diálogos, tensões, detalhes da humilhação e a virada final. NÃO encurte.
"cta_word": UMA palavra curta e marcante da história (objeto ou símbolo que aparece no texto, ex.: "anel", "guarda-chuva"), que o público vai comentar.
"description": ~1400 caracteres: sinopse sem spoiler total, a linha "Esta história é uma obra de ficção.", uma pergunta para os comentários, e CTA de like e inscrição no canal O Desfecho Inesperado.
"characters": lista de 2 a 4 personagens adultos principais, cada um {{"id":"A","name":"nome","look":"descrição VISUAL fixa em INGLÊS, curta (máx 15 palavras): etnia brasileira, idade, cabelo, rosto, roupa exata e cor"}}. A roupa deve ser a mesma na história inteira (salvo virada explicitamente descrita).
"scenes": EXATAMENTE 50 cenas na ordem da história, cobrindo do começo ao fim de forma uniforme. Cada cena: {{"chars":["A"],"shot":"descrição visual em INGLÊS, 15-30 palavras: enquadramento (wide/medium/close-up), local, ação, emoção, luz"}}. "chars" lista os ids dos personagens visíveis (pode ser vazia para planos de ambiente). Varie enquadramentos. Nada de texto, letreiros, logos, telas com escrita. Sem crianças.
"thumbnail_text": DUAS linhas curtas em CAIXA ALTA separadas por |
"thumbnail_shot": cena em INGLÊS para a capa: close-up dramático da confrontação, rostos expressivos, espaço escuro embaixo para texto.

Saída: APENAS JSON válido com as chaves: title, description, tags (até 15), thumbnail_text, thumbnail_shot, cta_word, characters, scenes, script.'''

MIN_WORDS = 1580

def ensure_min_words(data, model_used):
    """If the generated script is too short (< 1580 words, risking < 10 min), expand it once via Gemini."""
    words = len(data["script"].split())
    if words >= MIN_WORDS:
        return data
    print(f"Script too short ({words} words < {MIN_WORDS}), expanding to 1750-2050 words...", flush=True)
    exp_prompt = (
        f"Expanda a narração abaixo para ter ENTRE 1750 e 2050 palavras em português do Brasil (atualmente tem {words} palavras).\n"
        f"Mantenha EXATAMENTE os mesmos personagens, nomes, cenário, enredo, reviravolta final e a palavra-chave '{data['cta_word']}' presente no texto.\n"
        f"Aprofunde os diálogos, as reações emocionais, os detalhes das cenas e a tensão dramática, em terceira pessoa fluida para narração em voz alta.\n"
        f"Regras obrigatórias: sem rubricas/colchetes, sem crianças, sem insinuação sexual/adultério, sem conteúdo esotérico.\n"
        f"Retorne APENAS JSON válido: {{\"script\": \"texto expandido completo\"}}\n\n"
        f"ROTEIRO ATUAL:\n{data['script']}"
    )
    exp_body = {"contents":[{"parts":[{"text":exp_prompt}]}],"generationConfig":{"responseMimeType":"application/json","temperature":0.85,"maxOutputTokens":16000}}
    for m in MODELS:
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                data=json.dumps(exp_body).encode(), headers={"Content-Type":"application/json","x-goog-api-key":KEY})
            d = json.load(urllib.request.urlopen(req, timeout=240))
            txt = "".join(p.get("text","") for p in d["candidates"][0]["content"]["parts"]).strip()
            txt = txt[txt.find("{"): txt.rfind("}")+1]
            parsed = json.loads(txt)
            new_script = (parsed.get("script") or "").strip()
            if len(new_script.split()) > words:
                data["script"] = new_script
                print(f"Expanded script via {m}: {words} -> {len(new_script.split())} words", flush=True)
                return data
        except Exception as e:
            print(f"Expand attempt {m} failed: {e}", flush=True)
    return data

body = {"contents":[{"parts":[{"text":PROMPT}]}],"generationConfig":{"responseMimeType":"application/json","temperature":0.95,"maxOutputTokens":16000}}
last = None
for model in MODELS:
    for attempt in range(2):
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=json.dumps(body).encode(), headers={"Content-Type":"application/json","x-goog-api-key":KEY})
            d = json.load(urllib.request.urlopen(req, timeout=300))
            txt = "".join(p.get("text","") for p in d["candidates"][0]["content"]["parts"])
            (out/"gemini_raw.txt").write_text(txt, encoding="utf-8")
            t = txt.strip(); t = t[t.find("{"): t.rfind("}")+1]
            data = json.loads(t)
            for k in ("title","description","tags","script","characters","scenes","cta_word"):
                assert k in data, k
            assert len(data["scenes"]) >= 30, "few scenes"
            data = ensure_min_words(data, model)
            data["model"] = model
            (out/"episode.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"OK model={model} title={data['title']!r} words={len(data['script'].split())} scenes={len(data['scenes'])} cta={data['cta_word']}")
            sys.exit(0)
        except urllib.error.HTTPError as e:
            last = f"{model} HTTP {e.code} {e.read()[:300]!r}"; print(last)
            if e.code == 429: time.sleep(60)
            else: break
        except Exception as e:
            last = f"{model} {type(e).__name__}: {e}"; print(last); time.sleep(5)

print(f"All Gemini models failed ({last}). Falling back to common.ai.generate...")
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from common.ai import generate
    text, prov = generate(PROMPT, want_json=True, max_tokens=16000, temperature=0.95)
    (out/"gemini_raw.txt").write_text(text, encoding="utf-8")
    t = text.strip(); t = t[t.find("{"): t.rfind("}")+1]
    data = json.loads(t)
    for k in ("title","description","tags","script","characters","scenes","cta_word"):
        assert k in data, k
    assert len(data["scenes"]) >= 30, "few scenes"
    data = ensure_min_words(data, prov)
    data["model"] = f"fallback-{prov}"
    (out/"episode.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK fallback-provider={prov} title={data['title']!r} words={len(data['script'].split())} scenes={len(data['scenes'])} cta={data['cta_word']}")
    sys.exit(0)
except Exception as ex:
    sys.exit(f"FAILED: All Gemini models failed and fallback also failed: {last} | Fallback error: {ex}")
