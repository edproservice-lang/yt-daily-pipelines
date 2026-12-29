#!/usr/bin/env python3
"""Title validation and complete fallback titles for Desfecho Shorts."""
import re

MAX_TITLE = 55
SUFFIX = " #shorts"

FALLBACKS = {
    "trabalho": ("Ele humilhou a funcionária na frente de todos", "A funcionária revelou quem realmente era"),
    "heranca": ("A família desprezou quem cuidava do avô", "O testamento revelou uma surpresa à família"),
    "hospital": ("O médico tratou mal a nova paciente", "A paciente surpreendeu a equipe do hospital"),
    "familia": ("A família humilhou o convidado no jantar", "O jantar de família terminou numa reviravolta"),
    "negocio": ("O cliente humilde foi expulso do atendimento", "O cliente humilde surpreendeu todos ali"),
    "servico": ("Humilharam o cliente na frente de todos", "Ninguém esperava descobrir quem era o cliente"),
    "rural": ("O trabalhador foi demitido diante de todos", "O patrão dependia do trabalhador que demitiu"),
}
GENERIC = ("Ele humilhou a pessoa errada diante de todos", "Ninguém esperava o que aconteceu depois")


def valid_short_title(value):
    if not isinstance(value, str):
        return None
    t = re.sub(r"\s+", " ", value).strip()
    t = re.sub(r"\s*#shorts\b", "", t, flags=re.I).strip()
    if not t or len(t) < 12:
        return None
    if "…" in t or ".." in t or "․" in t or "#" in t or "<" in t or ">" in t:
        return None
    if len(t + SUFFIX) > MAX_TITLE:
        return None
    return t + SUFFIX


def choose_short_title(ep, idx, text="", preferred=None, exclude=()):
    candidates = []
    if preferred:
        candidates.append(preferred)
    for c in candidates:
        v = valid_short_title(c)
        if v and v not in exclude:
            # Do not reuse the clip's opening narration as its title.
            bare = v[:-len(SUFFIX)].strip(" .!?").lower()
            opening = re.split(r"(?<=[.!?])\s+", (text or "").strip())[0].strip(" .!?").lower()
            if bare != opening:
                return v
    pos = 0 if idx == 1 else 1
    theme = ep.get("theme_id") if isinstance(ep, dict) else None
    pair = list(FALLBACKS.get(theme, GENERIC))
    for c in [pair[pos], pair[1 - pos], *GENERIC, "A verdade mudou tudo para essas pessoas", "Uma injustiça que terminou de outro jeito"]:
        v = valid_short_title(c)
        if v and v not in exclude:
            return v
    return "Uma reviravolta que ninguém esperava #shorts"
