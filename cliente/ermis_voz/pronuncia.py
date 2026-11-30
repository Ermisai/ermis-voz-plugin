"""O texto que vai para a voz: limpo para fala (sem código, markdown nem URLs), números e símbolos por extenso. A
pronúncia fica com a rota de voz padrão da Ermis Voice API.

"""

from __future__ import annotations

import re

from ermis_voz.fala import normalizar, soletrar_siglas
from ermis_voz.falavel import estilo_falado

_FENCE = re.compile(r"```.*?(```|$)", re.DOTALL)
_INLINE = re.compile(r"`([^`]*)`")
_URL = re.compile(r"https?://\S+")
_MD = re.compile(r"[*_#>|~]+")
_EXT = re.compile(r"(?<=\w)\.(py|js|ts|tsx|jsx|json|md|yaml|yml|toml|txt|html|css|sh|sql|csv)\b", re.IGNORECASE)


def para_fala(texto: str) -> str:
    """O que o TTS deve ler: sem blocos de código, markdown nem URLs; números, unidades, símbolos e código
    por extenso (fala.normalizar); extensões ditas ("ponto py")."""
    texto = _FENCE.sub(". Tem código na tela. ", texto)
    texto = _INLINE.sub(r"\1", texto)
    texto = _URL.sub(" o link ", texto)
    # markdown: ênfase, títulos e citações no começo da linha, tabelas; ">=" e "->" ficam para o normalizador
    texto = re.sub(r"(?m)\*{1,3}|^\s*(?:#{1,6}|>+)\s*|(?<!\w)\|(?!\w)|(?<=\s)_(?=\S)|(?<=\S)_(?=\s)", " ", texto)
    texto = estilo_falado(texto)  # frases inteiras e curtas, apartes entre vírgulas (falavel.py)
    texto = _EXT.sub(lambda m: " ponto " + m.group(1).lower(), texto)
    texto = normalizar(texto)
    texto = re.sub(r"(?<=\w)/(?=\w)", " barra ", texto)
    return " ".join(texto.split())


def preparar(texto: str) -> str:
    """O que a voz deve dizer, pronto para o ``speak`` da Voice API."""
    return soletrar_siglas(para_fala(texto))
