"""Confere, sem coletar nada, se as URLs de que o catálogo depende ainda existem.

Em novembro de 2026 o bucket do MapBiomas passou a responder 403 e a
verificação semanal não acusou: a falha só aparecia no meio de uma coleta
inteira (camada ``rotas``), e essa camada estourava o limite de 5 horas do
runner antes de escrever o resumo. Esta camada é curta e olha as origens
direto: para cada arquivo declarado nas specs de arquivos HTTP e para cada
portal do catálogo, faz um GET de um byte (``Range``) sem ler o corpo.

Critérios:

- ``FALHA``: arquivo de spec com resposta 4xx ou 5xx, sem resposta, ou com
  redirecionamento permanente (301 ou 308) para outro endereço, que é a URL
  mudando antes de quebrar. Em specs de período (``selector="periodo"``) o mês
  ainda não publicado responde 403 ou 404 e é normal; a spec só falha se
  nenhum dos períodos sondados responder.
- ``AVISO``: página de entrada de portal ou API sem resposta boa (a URL de
  entrada é leve, mas não é o arquivo que a coleta baixa), ou host que o
  runner não alcança (ver ``_origens.py``).

    python scripts/verificar_origens.py [--saida reports/...] [--workers 6]

Código de saída 1 se houver ``FALHA``. As linhas ``FALHA`` e ``AVISO`` entram
no resumo da verificação semanal.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _origens import ALCANCE  # noqa: E402

# No máximo esta quantidade de arquivos por spec (primeiro, último e espaçados).
AMOSTRA_POR_SPEC = 6
# Pausa entre duas chamadas ao mesmo host (o WAF do CGU recusa rajada).
PAUSA_POR_HOST = 0.4
TIMEOUT = 30.0

# Redirecionamento permanente conhecido e aceito (url de origem sem esquema).
MUDANCAS_ACEITAS: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Alvo:
    chave: str
    url: str
    grupo: str  # "recurso" (arquivo de spec) ou "portal" (página de entrada)
    periodo: bool = False
    user_agent: Optional[str] = None
    probe: str = "head"  # igual ao da spec: "head" ou "range" (GET de 1 byte)


@dataclass
class Resposta:
    status: Optional[int]
    movido_para: Optional[str] = None
    erro: Optional[str] = None
    segundos: float = 0.0


@dataclass
class Linha:
    nivel: str  # "FALHA" ou "AVISO"
    chave: str
    texto: str
    urls: List[str] = field(default_factory=list)

    def formatar(self) -> str:
        return f"{self.nivel:<6} {self.chave:<44} {self.texto}"


Sonda = Callable[[Alvo], Resposta]


def _normaliza(url: str) -> Tuple[str, str]:
    partes = urlsplit(url)
    return partes.netloc.lower(), partes.path.rstrip("/")


def mudou_de_endereco(origem: str, destino: str) -> bool:
    """Host ou caminho diferente (http para https e barra final não contam)."""
    return _normaliza(origem) != _normaliza(destino)


def sonda_http(alvo: Alvo) -> Resposta:
    import httpx

    from guaraci.arquivos.http_files import HttpFileClient
    from guaraci.arquivos.tls import ssl_context_for

    headers = {"User-Agent": alvo.user_agent or HttpFileClient.USER_AGENT}
    usa_range = alvo.probe == "range" or alvo.grupo == "portal"
    if usa_range:
        headers["Range"] = "bytes=0-0"
    resposta_final = Resposta(None, None, "sem tentativa")
    for tentativa in range(2):
        if tentativa:
            time.sleep(3)  # uma segunda chance: a origem oscila
        inicio = time.monotonic()
        try:
            with httpx.Client(
                timeout=TIMEOUT, follow_redirects=True, headers=headers, verify=ssl_context_for(alvo.url) or True
            ) as cliente:
                # Mesmo método da coleta (HEAD, ou GET de 1 byte nas specs ``range``); sem ler o corpo.
                with cliente.stream("GET" if usa_range else "HEAD", alvo.url) as resposta:
                    movido = None
                    for salto in resposta.history:
                        if salto.status_code in (301, 308):
                            movido = str(resposta.url)
                            break
                    resposta_final = Resposta(resposta.status_code, movido, None, time.monotonic() - inicio)
        except Exception as exc:  # noqa: BLE001  (timeout, DNS, TLS, reset)
            resposta_final = Resposta(None, None, f"{type(exc).__name__}: {exc}"[:160], time.monotonic() - inicio)
        if resposta_final.status is not None and resposta_final.status < 500:
            break
    return resposta_final


def _amostra(itens: Sequence[Any], limite: int) -> List[Any]:
    if len(itens) <= limite:
        return list(itens)
    passo = (len(itens) - 1) / (limite - 1)
    return [itens[round(i * passo)] for i in range(limite)]


def enumera_alvos() -> List[Alvo]:
    """Arquivos das specs HTTP e páginas de entrada de portais e APIs."""
    from guaraci.arquivos.http_files import HTTP_FILES
    from guaraci.services.origins import HTTP_PROBE_URL_BY_MODE, _ckan_probe_urls
    from guaraci.services.sources import arquivos

    specs = list(HTTP_FILES.values()) + [s for m in arquivos._EXTRA_MODULES for s in m.SPECS]
    alvos: List[Alvo] = []
    for spec in specs:
        recursos = [r for r in spec.resources if urlsplit(r.url).scheme in ("http", "https")]
        periodo = spec.selector == "periodo"
        limite = AMOSTRA_POR_SPEC if periodo else 25
        for recurso in _amostra(recursos, limite):
            alvos.append(Alvo(spec.key, recurso.url, "recurso", periodo, spec.user_agent, spec.probe))
    for modo, url in sorted(HTTP_PROBE_URL_BY_MODE.items()):
        alvos.append(Alvo(f"portal:{modo}", url, "portal"))
    for chave, url in sorted(_ckan_probe_urls().items()):
        alvos.append(Alvo(f"portal:{chave}", url, "portal"))
    return alvos


def _ruim(resposta: Resposta) -> bool:
    return resposta.status is None or resposta.status >= 400


def _descricao(alvo: Alvo, resposta: Resposta) -> str:
    codigo = f"HTTP {resposta.status}" if resposta.status is not None else (resposta.erro or "sem resposta")
    return f"{codigo} em {alvo.url}"


def julga(alvos: Sequence[Alvo], respostas: Dict[Alvo, Resposta]) -> List[Linha]:
    """Transforma as respostas em linhas FALHA e AVISO, por chave."""
    por_chave: Dict[str, List[Alvo]] = {}
    for alvo in alvos:
        por_chave.setdefault(alvo.chave, []).append(alvo)
    linhas: List[Linha] = []
    for chave, grupo in por_chave.items():
        feitos = [(a, respostas[a]) for a in grupo if a in respostas]
        ruins = [(a, r) for a, r in feitos if _ruim(r)]
        movidos = [
            (a, r) for a, r in feitos
            if r.movido_para
            and mudou_de_endereco(a.url, r.movido_para)
            and not any(a.url.split("://", 1)[-1] == aceita for aceita in MUDANCAS_ACEITAS)
        ]
        if grupo[0].grupo == "portal":
            # Raiz de bucket ou de API responde 400, 403 ou 404 sem ser defeito: o
            # que importa na entrada é o host responder (sem 5xx nem timeout).
            for alvo, resposta in [(a, r) for a, r in ruins if r.status is None or r.status >= 500]:
                linhas.append(Linha("AVISO", chave, f"entrada do portal sem resposta boa: {_descricao(alvo, resposta)}", [alvo.url]))
            continue
        if grupo[0].periodo and ruins and len(ruins) < len(feitos):
            ruins = []  # mês não publicado é normal; basta um período responder
        for alvo, resposta in ruins:
            linhas.append(Linha("FALHA", chave, _descricao(alvo, resposta), [alvo.url]))
        for alvo, resposta in movidos:
            linhas.append(Linha(
                "FALHA", chave,
                f"o endereço mudou (redirecionamento permanente): {alvo.url} -> {resposta.movido_para}",
                [alvo.url],
            ))
    return linhas


def rebaixa_inalcancaveis(linhas: List[Linha]) -> List[Linha]:
    """Falha que cita host que o runner não alcança vira aviso (ver ``_origens.py``)."""
    for linha in linhas:
        host = ALCANCE.afetado(linha.texto)
        if linha.nivel == "FALHA" and host:
            linha.nivel = "AVISO"
            linha.texto = f"origem inalcançável a partir do runner ({host}): {linha.texto}"
    return linhas


def executa(alvos: Sequence[Alvo], sonda: Sonda, workers: int, pausa: float) -> Dict[Alvo, Resposta]:
    travas: Dict[str, threading.Lock] = {}
    mestre = threading.Lock()
    ultimo: Dict[str, float] = {}

    def um(alvo: Alvo) -> Tuple[Alvo, Resposta]:
        host = urlsplit(alvo.url).netloc.lower()
        with mestre:
            trava = travas.setdefault(host, threading.Lock())
        with trava:
            espera = pausa - (time.monotonic() - ultimo.get(host, 0.0))
            if espera > 0:
                time.sleep(espera)
            resposta = sonda(alvo)
            ultimo[host] = time.monotonic()
        return alvo, resposta

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(um, alvos))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--saida", default="")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    ALCANCE.sondar()
    alvos = enumera_alvos()
    t0 = time.monotonic()
    respostas = executa(alvos, sonda_http, args.workers, PAUSA_POR_HOST)
    linhas = rebaixa_inalcancaveis(julga(alvos, respostas))
    falhas = [l for l in linhas if l.nivel == "FALHA"]
    avisos = [l for l in linhas if l.nivel == "AVISO"]

    saida = Path(args.saida or ROOT / "reports" / f"verificacao_origens_{datetime.now():%Y%m%d_%H%M}.json")
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(
        [{"nivel": l.nivel, "chave": l.chave, "texto": l.texto} for l in linhas],
        ensure_ascii=False, indent=1,
    ), encoding="utf-8")
    chaves = len({a.chave for a in alvos})
    print(f"{chaves} fontes, {len(alvos)} URLs, {len(falhas)} falhas, {len(avisos)} com aviso, "
          f"{time.monotonic() - t0:.0f}s -> {saida}")
    for linha in falhas + avisos:
        print(linha.formatar())
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
