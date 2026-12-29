#!/usr/bin/env python3
"""One Gemini text call -> episode.json (title, description, tags, script, characters, scenes, cta_word).
Uses ONLY the TV Receitas key (gemini_clave_vision_key_alt). Usage: gen_episode.py OUTDIR [theme]"""
import json, os, re, sys, time, urllib.request, urllib.error
from pathlib import Path
KEY = Path("/home/box/.secrets/gemini_clave_vision_key_alt").read_text().strip()
MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
THEMES = [
    ("heranca", "Herança e família interesseira: filhos adultos, irmãos ou cunhados desprezam um parente simples ou idoso; na leitura do testamento, descobre-se quem realmente cuidou da família."),
    ("hospital", "Hospital ou clínica particular: um médico ou recepcionista arrogante maltrata um paciente adulto ou uma enfermeira novata, que se revela auditora, cirurgiã-chefe ou pessoa responsável por financiar aquela ala."),
    ("familia", "Sogra ou família rica contra genro ou nora trabalhador(a): durante um jantar de família, a pessoa considerada pobre é humilhada; depois se descobre que ela é dona da empresa que sustenta o negócio daquela família."),
    ("negocio", "Banco, cartório ou imobiliária: um cliente simples, com roupa de trabalho, é tratado com desprezo ou mandado embora; ele estava ali para comprar um imóvel à vista ou realizar uma negociação importante."),
    ("servico", "Restaurante fino, companhia aérea ou hotel de luxo: um cliente ou passageiro é tratado com desprezo; ele era um inspetor, chef renomado ou investidor. Não use gerente de hotel."),
    ("rural", "Fazenda, oficina ou construtora: um caseiro, mecânico ou mestre de obras é demitido com desprezo; ele era o único que conhecia um defeito ou contrato importante, ou era o verdadeiro sócio."),
    ("trabalho", "Alguém arrogante e poderoso humilha em público uma pessoa simples e trabalhadora, como uma faxineira; a pessoa humilhada tem uma identidade ou posição escondida que é revelada no final, com justiça e dignidade. Não use hotel nem gerente de hotel."),
]

from datetime import datetime, date
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parent))
from short_titles import choose_short_title

def episode_date(out):
    for value in (out.resolve().name, os.environ.get("DATE", "")):
        try:
            return date.fromisoformat(value)
        except (ValueError, TypeError):
            pass
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()

def select_theme(day, state_root=None):
    if state_root is None:
        titles = os.environ.get("DESFECHO_TITLES_FILE")
        if titles:
            state_root = Path(titles).resolve().parent
        else:
            state_root = Path(__file__).resolve().parents[2] / "state" / "desfecho"
    previous = []
    root = Path(state_root)
    if root.is_dir():
        for f in root.glob("*/episode.json"):
            try:
                d = date.fromisoformat(f.parent.name)
                if d >= day:
                    continue
                data = json.loads(f.read_text(encoding="utf-8"))
                # Episodes before rotation used the original workplace theme.
                previous.append((d, data.get("theme_id") or "trabalho"))
            except (ValueError, OSError, AttributeError):
                continue
    idx = day.toordinal() % len(THEMES)
    if previous:
        prev_day, prev_theme = max(previous)
        ids = [t[0] for t in THEMES]
        if prev_theme in ids:
            idx = (ids.index(prev_theme) + 1) % len(THEMES)
    return THEMES[idx]

def finalize_episode(data):
    data["theme_id"] = theme_id
    data["theme"] = theme
    raw = data.get("shorts")
    if not isinstance(raw, list):
        raw = []
    result = []
    for idx in range(2):
        item = raw[idx] if idx < len(raw) and isinstance(raw[idx], dict) else {}
        title = choose_short_title(data, idx + 1, preferred=item.get("title"),
                                   exclude=[x["title"] for x in result])
        hook = item.get("hook")
        result.append({"title": title, "hook": hook.strip() if isinstance(hook, str) else ""})
    data["shorts"] = result
    return data

if len(sys.argv) > 2 and sys.argv[2].strip():
    theme_id = "personalizado"
    theme = sys.argv[2]
else:
    theme_id, theme = select_theme(episode_date(out))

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
- Título limpo, só português, sem typo, com gancho forte adequado ao tema escolhido
- Tom dramático e emocional, injustiça ou conflito, virada e justiça no final. Siga o tema escolhido e não repita a história da faxineira, a menos que o tema seja esse.
- Narração em terceira pessoa, fluida, para ler em voz alta. Sem rubricas, colchetes ou nomes de locutor.

Tema: {theme}{titles_extra}

"script": OBRIGATORIAMENTE entre 1700 e 2100 palavras (cerca de 11 a 14 minutos narrados; mínimo absoluto 1600 palavras). Desenvolva bem os diálogos, tensões, detalhes da humilhação e a virada final. NÃO encurte.
"cta_word": UMA palavra curta e marcante da história (objeto ou símbolo que aparece no texto, ex.: "anel", "guarda-chuva"), que o público vai comentar.
"description": ~1400 caracteres: sinopse sem spoiler total, a linha "Esta história é uma obra de ficção.", uma pergunta para os comentários, e CTA de like e inscrição no canal O Desfecho Inesperado.
"characters": lista de 2 a 4 personagens adultos principais, cada um {{"id":"A","name":"nome","look":"descrição VISUAL fixa em INGLÊS, curta (máx 15 palavras): etnia brasileira, idade, cabelo, rosto, roupa exata e cor"}}. A roupa deve ser a mesma na história inteira (salvo virada explicitamente descrita).
"scenes": EXATAMENTE 50 cenas na ordem da história, cobrindo do começo ao fim de forma uniforme. Cada cena: {{"chars":["A"],"shot":"descrição visual em INGLÊS, 15-30 palavras: enquadramento (wide/medium/close-up), local, ação, emoção, luz"}}. "chars" lista os ids dos personagens visíveis (pode ser vazia para planos de ambiente). Varie enquadramentos. Nada de texto, letreiros, logos, telas com escrita. Sem crianças.
"thumbnail_text": DUAS linhas curtas em CAIXA ALTA separadas por |
"thumbnail_shot": cena em INGLÊS para a capa: close-up dramático da confrontação, rostos expressivos, espaço escuro embaixo para texto.

"shorts": lista de EXATAMENTE 2 objetos {{"title": "...", "hook": "..."}}, na ordem da história.
- O primeiro Short começa no momento do conflito; o segundo começa no início da reviravolta e termina antes de revelar o desfecho.
- "hook": copie EXATAMENTE uma frase completa do script, sem alterar nenhuma palavra. A frase deve começar diretamente no conflito ou na suspeita, sem descrição de cenário e sem depender da frase anterior. Escolha os dois ganchos depois das primeiras 120 palavras do script, para não interromper os Shorts com o pedido de inscrição.
- Cada Short terá de 20 a 38 segundos (aproximadamente 55 a 85 palavras seguidas a partir de "hook"). Os dois trechos não podem se sobrepor.
- "title": título próprio em português, curto, com no MÁXIMO 45 caracteres, sem hashtags, sem reticências e sem copiar a narração. Mostre personagem e conflito ou virada. Os dois títulos devem ser diferentes. Exemplo: "O médico humilhou a nova paciente".

Saída: APENAS JSON válido com as chaves: title, description, tags (até 15), thumbnail_text, thumbnail_shot, cta_word, characters, scenes, script, shorts.'''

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
            data = finalize_episode(data)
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
    data = finalize_episode(data)
    (out/"episode.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK fallback-provider={prov} title={data['title']!r} words={len(data['script'].split())} scenes={len(data['scenes'])} cta={data['cta_word']}")
    sys.exit(0)
except Exception as ex:
    sys.exit(f"FAILED: All Gemini models failed and fallback also failed: {last} | Fallback error: {ex}")
