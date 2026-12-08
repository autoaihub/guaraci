"""Varredura das rotas do Guaraci em todas as fontes do catálogo.

Camada ``offline`` (padrão): nada é baixado. Para cada fonte exercita as
rotas da API que a interface chama (``/sources``, ``/sources/{s}/schema``,
``/themes``, ``/presets``), os comandos da CLI que não coletam (``fetch
schema``, ``fetch fields``, ``fetch list``, ``orchestrate profiles``), o
perfil do orquestrador e a validação do pedido que a interface montaria com
os valores padrão do formulário.

Camada ``discovery``: chama ``POST /sources/{s}/discovery`` (o botão
"Estimar volume") em toda fonte que o oferece. Vai à rede, mas só lista.

Camada ``jobs``: dispara pela API de jobs uma coleta pequena por fonte e
confere estado final, eventos e arquivos. Vai à rede e baixa dado.

    python scripts/verificar_rotas.py [--camada offline|discovery|jobs]
                                      [--fontes a,b] [--saida reports/...]

O relatório sai em JSON (uma entrada por fonte e verificação) e o resumo no
terminal. Código de saída 1 se alguma verificação falhar.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _origens import ALCANCE, MOTIVO as MOTIVO_ORIGEM, aplica_fatia  # noqa: E402
from _temporarios import pasta_temporaria  # noqa: E402

# Os jobs de teste não podem cair no histórico real (data/jobs): a raiz de
# dados precisa estar definida antes do import, que instancia o serviço.
if "GUARACI_DATA_ROOT" not in os.environ:
    os.environ["GUARACI_DATA_ROOT"] = str(pasta_temporaria("guaraci_verif_"))

from click.testing import CliRunner  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from guaraci.api.main import app  # noqa: E402
from guaraci.cli.main import app as cli_app  # noqa: E402

# Janelas pequenas por modo, para a camada ``jobs``: o objetivo é provar que a
# rota funciona de ponta a ponta, não trazer a série inteira.
_SMALL = {
    "start_month": 1, "end_month": 1, "month": 1,
    # UF só nas FTP (reduz o volume). Nas APIs o recorte de UF combinado com
    # duas páginas dava falso vazio: as páginas lidas eram de outros estados.
    "states": ["AC"],
    "max_pages": 2, "batch_size": 100, "page_size": 50, "limit": 50, "max_files": 1,
}

# Um mês só dos zips mensais da CGU (ver o comentário nas quatro fontes abaixo).
_CGU_UM_MES: Dict[str, Any] = {"anos": ["2026"], "meses": ["01"], "start_year": None, "end_year": None}

# Campos que o usuário teria de preencher, ou recortes que evitam trazer
# centenas de MB (SINAN nacional por agravo, dengue incluída).
_OVERRIDES: Dict[str, Dict[str, Any]] = {
    # Um mês de SIH em vez do ano: AC com todos os grupos passava de 2 milhões de linhas.
    "sih": {"months": ["1"]},
    "sinan": {"diseases": ["HANS"]},
    "pce": {"states": ["BA"]},
    "resp": {"states": ["BA"]},  # RESPAC24 vem sem registro da origem
    "inmet_estacoes": {"ufs": ["AC"]},
    "nasa_power": {"latitude": "-23.55", "longitude": "-46.63",
                   "start_date": "2024-01-01", "end_date": "2024-01-31"},
    "nasa_firms": {"start_date": "2024-09-01", "end_date": "2024-09-02"},
    "nasa_gpm": {"latitude": "-23.55", "longitude": "-46.63",
                 "start_date": "2024-01-01", "end_date": "2024-01-07"},
    "cetesb_qualar_horario": {"stations": ["Ibirapuera"], "parameters": ["O3"],
                              "start_date": "2024-01-01", "end_date": "2024-01-03"},
    "cnes_estabelecimentos_por_codigo_cnes": {"codigo_cnes": "2077485"},
    "cnes_tipounidades_por_codigo_tipo_unidade": {"codigo_tipo_unidade": "5"},
    "economia_da_saude_bps": {"codigoCatmat": "BR0267614"},  # prova a normalização
    # Microdados de inquérito: o ano padrão (2023) não tem edição nessas duas,
    # e a fonte responde com aviso e sem arquivo, que é o comportamento certo.
    "ibge_pense": {"start_year": 2009, "end_year": 2009},
    "ibge_pnadc_trimestre3": {"start_year": 2024, "end_year": 2024},
    # Sem UF, o SICONFI consulta os 5,6 mil entes um a um.
    "siconfi_dca_despesa_funcao": {"uf": ["AC"]},
    "siconfi_rreo_saude": {"uf": ["AC"]},
    # No WFS o page_size é o tamanho da página, não um teto: com 50 o DETER
    # Amazônia de um ano passava de mil páginas e estourava o tempo.
    "inpe_deter_amazonia": {"page_size": 50000},
    "inpe_deter_cerrado": {"page_size": 50000},
    "inpe_prodes": {"page_size": 50000},
    # Leva 5 (2026-10-20): o padrão dessas traria centenas de MB ou minutos de
    # coleta; o recorte abaixo é o menor que ainda exercita o caminho inteiro.
    "ibge_censo2022_amostra": {"ufs": ["AC"], "tabelas": ["mortalidade"]},
    "ibge_pnad_covid19": {"meses": ["05"]},
    "ibge_pnad_saude": {"start_year": 1998, "end_year": 1998, "tabelas": ["domicilios"]},
    "mds_misocial": {"start_year": 2024, "end_year": 2024, "grupos": ["bpc"]},
    # Zips mensais da CGU. Sem "meses" o pedido traz o ano inteiro: no BPC (130 a 190 MB
    # por zip) e no Novo Bolsa Família (330 MB) eram 9 GB de CSV em disco e até 9 GB de
    # memória ao ler (medido em 2026-11-03; derrubava o runner da verificação semanal),
    # e o WAF da origem recusa (405) quem pede uma dúzia de zips em poucos minutos.
    # start_year/end_year nulos: a janela de anos do verificador (2023) valia mais que
    # "anos" e anulava o filtro de ano.
    "cgu_bpc": _CGU_UM_MES,
    "cgu_novo_bolsa_familia": _CGU_UM_MES,
    "cgu_despesas_execucao": _CGU_UM_MES,
    "cgu_transferencias": _CGU_UM_MES,
}

# Endpoints do DEMAS que respondem 200 com lista vazia sem filtro algum
# (conferido com curl em 2026-09-24): o vazio é da origem, não do Guaraci.
_ORIGEM_VAZIA = {
    "ciencia_tecnologia_plataformabr_pesquisa_saude",
    "ciencia_tecnologia_plataformabr_projeto_aprovado",
    "atencao_primaria_pmmb_relatorio_historico_cadastro_cnes",
    "saude_indigena_acompanhamento_obra_infraestrutura_saude",
    "vigilancia_e_meio_ambiente_sistema_de_informacao_sobre_nascidos_vivos",
    # Conferido com curl em 2026-10-13: a API devolve a lista vazia.
    "saude_indigena_sesai_hepatites_virais",
    "saude_indigena_sesai_obitos",
}

# Fontes sem recorte pequeno: o menor arquivo do PNI tem 0,8 GB e o do SISVAN
# 1 GB comprimidos (medido em 2026-10-19), mais de 8 GB em CSV, e o pedido
# padrão traz o ano inteiro. A coleta não cabe no runner; a verificação confere
# na origem que os arquivos do pedido padrão existem e são zip, sem baixá-los.
_SO_CABECALHO = {"pni_doses_aplicadas_arquivos", "sisvan_estado_nutricional_arquivos",
                 "inpe_sisam"}  # SISAM: 130 a 217 MB por ano


def confere_cabecalho(s: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Arquivos do pedido existem na origem e começam como zip (HEAD + 4 bytes)."""
    from urllib.request import Request, urlopen

    from guaraci.arquivos.http_files import HttpFileClient, HttpFileClientError, HttpFileDataSource

    fonte = HttpFileDataSource(dataset=s)
    recursos = fonte._select(params.get("indicadores"), params.get("anos"), params.get("meses"))
    cliente = HttpFileClient(timeout_seconds=60)
    publicados: Dict[str, int] = {}
    ausentes: List[str] = []
    for recurso in recursos:
        try:
            remoto = cliente.head(recurso.url)
        except HttpFileClientError as exc:
            # Mês ainda não publicado: o S3 responde 403 (o bucket não deixa
            # listar). A fonte transforma isso em aviso, e aqui também não é
            # falha enquanto houver algum publicado.
            if exc.status not in (403, 404):
                raise
            ausentes.append(recurso.code)
            continue
        req = Request(recurso.url, headers={"Range": "bytes=0-3", "User-Agent": HttpFileClient.USER_AGENT})
        with urlopen(req, timeout=60) as resp:
            assinatura = resp.read(4)
        assert assinatura == b"PK\x03\x04", f"{recurso.code} não começa como zip: {assinatura!r}"
        publicados[recurso.code] = remoto.size or 0
    assert publicados, f"nenhum arquivo publicado para {params.get('anos')}: ausentes {ausentes}"
    return {
        "so_cabecalho": True,
        "publicados": len(publicados),
        "gb": round(sum(publicados.values()) / 1e9, 2),
        "ainda_nao_publicados": ausentes,
    }


# Recusa por credencial ausente é o comportamento certo sem a chave; a
# verificação então só exige que a mensagem diga qual variável definir.
_CREDENCIAIS = ("GUARACI_FIRMS_MAP_KEY", "GUARACI_EARTHDATA_TOKEN",
                "GUARACI_ANA_", "GUARACI_QUALAR_")


def ui_payload(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Reproduz ``buildPayload()`` de app.js com o formulário intocado."""
    params: Dict[str, Any] = {}
    for spec in schema["params"]:
        name, kind, default = spec["name"], spec["type"], spec.get("default")
        if kind == "boolean":
            params[name] = bool(default)
        elif kind == "integer":
            if default is not None:
                params[name] = int(default)
            elif spec.get("required"):
                params[name] = None
        elif kind == "string_list":
            if isinstance(default, list) and default:
                params[name] = [str(v) for v in default]
        else:
            if default not in (None, ""):
                params[name] = str(default)
    return params


def linha_de_falha(fonte: str, verificacao: str, detalhe: Any) -> str:
    return f"FALHA  {fonte:<40} {verificacao}: {detalhe}"


class Relatorio:
    def __init__(self) -> None:
        self.linhas: List[Dict[str, Any]] = []

    def registra(self, fonte: str, verificacao: str, ok: bool, detalhe: Any = "") -> None:
        self.linhas.append({"fonte": fonte, "verificacao": verificacao, "ok": ok, "detalhe": detalhe})
        if not ok:
            # A falha sai na hora, com o mesmo texto do resumo final. Sem isso, se o
            # runner mata a camada antes do fim (limite de 5 h, memória), nenhuma
            # falha chega ao relatório: foi o que escondeu o 403 do MapBiomas.
            print(f"[parcial] {linha_de_falha(fonte, verificacao, detalhe)}", flush=True)

    def roda(self, fonte: str, verificacao: str, fn: Callable[[], Any]) -> Any:
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                resultado = fn()
            avisos = sorted({f"{w.category.__name__}: {w.message}" for w in caught})
            detalhe: Any = resultado if isinstance(resultado, (dict, str)) else ""
            if avisos:
                detalhe = {"resultado": detalhe, "avisos": avisos}
            self.registra(fonte, verificacao, True, detalhe)
            return resultado
        except AssertionError as exc:
            self.falha(fonte, verificacao, str(exc) or "assert")
        except Exception as exc:  # noqa: BLE001
            self.falha(fonte, verificacao, f"{type(exc).__name__}: {exc}"[:600])
        return None

    def falha(self, fonte: str, verificacao: str, texto: str) -> None:
        """Falha que cita host sondado e inalcançável do runner vira aviso."""
        host = ALCANCE.afetado(texto)
        if host:
            self.registra(fonte, verificacao, True,
                          {"aviso_origem": f"{MOTIVO_ORIGEM}: {host}", "erro": texto[:300]})
        else:
            self.registra(fonte, verificacao, False, texto)

    @property
    def falhas(self) -> List[Dict[str, Any]]:
        return [linha for linha in self.linhas if not linha["ok"]]


# --- camada offline ---------------------------------------------------------


def camada_offline(api: TestClient, fontes: List[Dict[str, Any]], rel: Relatorio) -> None:
    from guaraci.orchestrator.cadence import profile_for
    from guaraci.services.downloads import DownloadService

    service = DownloadService()
    # Largura folgada: a tabela do Rich dobra nomes longos em 80 colunas.
    cli = CliRunner(env={"COLUMNS": "400"})

    def globais() -> None:
        for rota in ("/", "/ui", "/health", "/themes", "/presets", "/jobs"):
            resp = api.get(rota)
            assert resp.status_code == 200, f"{rota} -> {resp.status_code}"
        temas = api.get("/themes").json()
        temas = temas.get("themes", temas) if isinstance(temas, dict) else temas
        for tema in temas:
            nome = tema["slug"] if isinstance(tema, dict) else tema
            resp = api.get("/sources", params={"theme": nome})
            assert resp.status_code == 200 and resp.json(), f"tema {nome} vazio"
        assert api.get("/sources", params={"theme": "nao_existe"}).status_code in (400, 404, 422)
        assert api.get("/sources/nao_existe/schema").status_code in (400, 404)
        for rota in ("/jobs/nao_existe", "/jobs/nao_existe/logs", "/jobs/nao_existe/output"):
            assert api.get(rota).status_code == 404, rota
        resp = api.post("/jobs", json={"source": "nao_existe", "params": {}})
        assert resp.status_code in (400, 404, 422), f"POST /jobs fonte inválida -> {resp.status_code}"
        for args in (["fetch", "list"], ["fetch", "themes"], ["fetch", "presets"],
                     ["orchestrate", "profiles"], ["--help"]):
            res = cli.invoke(cli_app, args)
            assert res.exit_code == 0, f"{' '.join(args)}: {res.output[-400:]}"

    rel.roda("*", "rotas globais e CLI de catálogo", globais)

    def presets() -> None:
        lista = api.get("/presets").json()
        lista = lista.get("presets", lista) if isinstance(lista, dict) else lista
        for item in lista:
            nome = item["name"]
            det = api.get(f"/presets/{nome}")
            assert det.status_code == 200, f"/presets/{nome}"
            res = cli.invoke(cli_app, ["fetch", "preset", nome])
            assert res.exit_code == 0, f"fetch preset {nome}: {res.output[-300:]}"
            for passo in det.json().get("steps", []):
                service.validate_source_params(passo["source"], passo.get("params") or {})

    rel.roda("*", "presets: rota, CLI e parâmetros de cada passo", presets)

    nomes_cli = cli.invoke(cli_app, ["fetch", "list"]).output

    for fonte in fontes:
        s = fonte["source"]

        def schema(s=s) -> Dict[str, Any]:
            resp = api.get(f"/sources/{s}/schema")
            assert resp.status_code == 200, resp.status_code
            corpo = resp.json()
            assert corpo["params"], "schema sem parâmetros"
            assert corpo["themes"], "fonte sem tema"
            vistos = set()
            for p in corpo["params"]:
                assert p["name"] not in vistos, f"parâmetro duplicado {p['name']}"
                vistos.add(p["name"])
                assert p["type"] in ("string", "integer", "boolean", "string_list"), p
                assert (p.get("description") or "").strip(), f"{p['name']} sem descrição"
                d, lo, hi = p.get("default"), p.get("minimum"), p.get("maximum")
                if p["type"] == "integer" and d is not None:
                    assert lo is None or d >= lo, f"{p['name']}: padrão {d} < mínimo {lo}"
                    assert hi is None or d <= hi, f"{p['name']}: padrão {d} > máximo {hi}"
                allowed = p.get("allowed_values")
                if allowed and d not in (None, "", []):
                    padroes = d if isinstance(d, list) else [d]
                    fora = [v for v in padroes if v not in allowed and str(v) not in map(str, allowed)]
                    assert not fora, f"{p['name']}: padrão {fora} fora de allowed_values"
            return corpo

        corpo = rel.roda(s, "GET /sources/{s}/schema", schema)

        def cli_schema(s=s) -> None:
            res = cli.invoke(cli_app, ["fetch", "schema", s])
            assert res.exit_code == 0, res.output[-400:]
            assert s in nomes_cli, "ausente de `fetch list`"

        rel.roda(s, "CLI fetch schema / list", cli_schema)

        def cli_fields(s=s) -> None:
            res = cli.invoke(cli_app, ["fetch", "fields", s])
            assert res.exit_code == 0, res.output[-400:]
            assert res.output.strip(), "saída vazia"
            return res.output.count("\n")

        rel.roda(s, "CLI fetch fields", cli_fields)

        rel.roda(s, "perfil do orquestrador", lambda s=s, m=fonte["mode"]: profile_for(s, m))

        if corpo:
            def valida_ui(s=s, corpo=corpo) -> str:
                # Campo obrigatório sem padrão (estação, código CNES,
                # coordenada) é entrada do usuário por desenho: aí o que se
                # exige é que a recusa nomeie o campo, e que POST /jobs a
                # devolva como 400 em vez de enfileirar um job condenado.
                pendentes = [p["name"] for p in corpo["params"] if p["required"] and p["default"] is None]
                try:
                    service.validate_source_params(s, ui_payload(corpo))
                except ValueError as exc:
                    citados = [n for n in pendentes if n in str(exc)] or [
                        n for n in ("codigoCatmat", "cnpjInstituicao") if n in str(exc)
                    ]
                    assert citados, f"recusa não nomeia o campo: {exc}"
                    resp = api.post("/jobs", json={"source": s, "params": ui_payload(corpo)})
                    assert resp.status_code == 400, f"POST /jobs -> {resp.status_code}"
                    return f"exige {', '.join(citados)} do usuário"
                assert not pendentes, f"{pendentes} obrigatórios sem padrão, mas aceitou vazio"
                return ""

            rel.roda(s, "pedido da interface com valores padrão é válido", valida_ui)

            def discovery_flag(s=s) -> None:
                anunciado = bool(fonte.get("supports_discovery"))
                assert anunciado == service.supports_discovery(s), "supports_discovery diverge"

            rel.roda(s, "supports_discovery coerente", discovery_flag)


# --- camada discovery -------------------------------------------------------


def camada_discovery(api: TestClient, fontes: List[Dict[str, Any]], rel: Relatorio) -> None:
    alvos = [f for f in fontes if f.get("supports_discovery")]

    def um(fonte: Dict[str, Any]) -> None:
        s = fonte["source"]
        schema = api.get(f"/sources/{s}/schema").json()
        params = ui_payload(schema)
        nomes = {p["name"] for p in schema["params"]}
        # Ano padrão do formulário (é o que o usuário estima sem mexer) e um
        # estado com dado em todo sistema, inclusive o PCE, só de área endêmica.
        if "states" in nomes:
            params["states"] = ["BA"]

        def chama() -> Dict[str, Any]:
            t0 = time.monotonic()
            resp = api.post(f"/sources/{s}/discovery", json={"params": params})
            assert resp.status_code == 200, f"{resp.status_code}: {resp.text[:400]}"
            corpo = resp.json()
            achados = corpo.get("files_found", corpo.get("documents_found", corpo.get("total_files")))
            assert achados, f"estimativa vazia: {json.dumps(corpo, ensure_ascii=False)[:300]}"
            return {"arquivos": achados, "s": round(time.monotonic() - t0, 1)}

        rel.roda(s, "POST /sources/{s}/discovery", chama)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(um, alvos))


# --- camada jobs ------------------------------------------------------------


def params_pequenos(schema: Dict[str, Any], s: str, output_dir: Path) -> Dict[str, Any]:
    """Pedido do formulário padrão, encolhido para uma coleta de teste."""
    nomes = {p["name"] for p in schema["params"]}
    params = ui_payload(schema)
    for chave, valor in _SMALL.items():
        if chave in nomes:
            spec = next(p for p in schema["params"] if p["name"] == chave)
            lo, hi = spec.get("minimum"), spec.get("maximum")
            if isinstance(valor, int) and hi is not None and valor > hi:
                valor = hi
            if isinstance(valor, int) and lo is not None and valor < lo:
                valor = lo
            allowed = spec.get("allowed_values")
            if allowed and isinstance(valor, list) and not set(valor) <= set(allowed):
                continue
            params[chave] = valor
    # Ano: o padrão do formulário; sem padrão (INMET, INPE), 2023.
    # Com start_year já preenchido pelo padrão da fonte, o fim acompanha o início.
    if params.get("start_year") is not None and "end_year" in nomes and params.get("end_year") is None:
        params["end_year"] = params["start_year"]
    for spec in schema["params"]:
        if spec["name"] in ("start_year", "end_year") and params.get(spec["name"]) is None:
            params[spec["name"]] = min(2023, spec.get("maximum") or 2023)
    params.update(_OVERRIDES.get(s, {}))
    params["output_dir"] = str(output_dir)
    if "output_format" in nomes and "output_format" not in params:
        params["output_format"] = "csv"
    return params


def camada_jobs(api: TestClient, fontes: List[Dict[str, Any]], rel: Relatorio, timeout: int) -> None:
    base = pasta_temporaria("guaraci_jobs_")

    def um(fonte: Dict[str, Any]) -> None:
        # inicio/fim por fonte: se a camada travar, o log diz qual fonte ficou sem fim.
        t0 = time.monotonic()
        print(f"inicio {fonte['source']}", flush=True)
        try:
            _um(fonte)
        finally:
            print(f"fim {fonte['source']} {time.monotonic() - t0:.0f}s", flush=True)

    def _um(fonte: Dict[str, Any]) -> None:
        s = fonte["source"]
        schema = api.get(f"/sources/{s}/schema").json()
        params = params_pequenos(schema, s, base / s)
        if s in _SO_CABECALHO:
            rel.roda(s, "POST /jobs (só cabeçalho: arquivos de vários GB)",
                     lambda: confere_cabecalho(s, params))
            return

        def roda() -> Dict[str, Any]:
            resp = api.post("/jobs", json={"source": s, "params": params})
            if resp.status_code == 400 and ("is required" in resp.text or "é obrigatório" in resp.text):
                # Campo que só o usuário preenche (estação da ANA): a recusa
                # nomeando o campo é o comportamento certo, já conferido na
                # camada offline.
                return {"pulada": resp.json().get("detail")}
            assert resp.status_code in (200, 201, 202), f"{resp.status_code}: {resp.text[:400]}"
            job_id = resp.json()["job_id"]
            fim = time.monotonic() + timeout
            job: Dict[str, Any] = {}
            while time.monotonic() < fim:
                job = api.get(f"/jobs/{job_id}").json()
                if job["status"] in ("completed", "failed", "canceled"):
                    break
                time.sleep(2)
            else:
                api.post(f"/jobs/{job_id}/cancel")
                raise AssertionError(f"estourou {timeout}s")
            logs = api.get(f"/jobs/{job_id}/logs").json()
            saida = api.get(f"/jobs/{job_id}/output")
            eventos = logs.get("events", logs) if isinstance(logs, dict) else logs
            erros = [e.get("message") for e in eventos if e.get("level") in ("error", "warning")]
            motivo = str(job.get("error") or erros[-3:])
            if job["status"] == "failed" and any(c in motivo for c in _CREDENCIAIS):
                return {"sem_credencial": motivo[:200]}
            assert job["status"] == "completed", f"{job['status']}: {motivo}"
            assert saida.status_code == 200, f"/output -> {saida.status_code}"
            arquivos = [p for p in (base / s).rglob("*") if p.is_file()]
            assert arquivos, "job terminou sem arquivo"
            vazios = [p.name for p in arquivos if p.stat().st_size == 0]
            exportados = saida.json().get("exported_files") or []
            if params.get("output_format") and not exportados and s not in _ORIGEM_VAZIA:
                # "Concluído" sem arquivo exportado é o defeito que mais
                # engana: a tela fica verde e o usuário não recebe dado.
                raise AssertionError(
                    f"concluído sem exportar: {saida.json().get('export_warning') or erros[-2:]}"
                )
            return {
                "arquivos": len(arquivos),
                "bytes": sum(p.stat().st_size for p in arquivos),
                "vazios": vazios,
                "exportados": len(saida.json().get("exported_files") or []),
                "export_warning": saida.json().get("export_warning"),
                "avisos_log": erros[:5],
            }

        rel.roda(s, "POST /jobs (coleta pequena)", roda)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(um, fontes))

    # Segunda tentativa para o que falhou: a origem oscila (um 500 do DEMAS
    # que some minutos depois), e a verificação semanal não deve abrir issue
    # por isso. O que falha duas vezes fica registrado como falha.
    falharam = {l["fonte"] for l in rel.falhas if l["verificacao"].startswith("POST /jobs")}
    if falharam:
        time.sleep(60)
        # A primeira falha fica guardada na linha da segunda tentativa: sem
        # ela, em 2026-10-19 dez fontes do IBGE passaram só na segunda e não
        # ficou registro do que a origem tinha feito.
        primeira = {
            l["fonte"]: str(l["detalhe"])[:300]
            for l in rel.linhas
            if l["fonte"] in falharam and not l["ok"]
        }
        rel.linhas = [l for l in rel.linhas if not (l["fonte"] in falharam and not l["ok"])]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(um, [f for f in fontes if f["source"] in falharam]))
        for linha in rel.linhas:
            if linha["fonte"] in falharam and linha["ok"]:
                linha["detalhe"] = {
                    "segunda_tentativa": True,
                    "primeira_falha": primeira.get(linha["fonte"]),
                    "resultado": linha["detalhe"],
                }


# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--camada", default="offline", choices=["offline", "discovery", "jobs"])
    parser.add_argument("--fontes", default="")
    parser.add_argument("--excluir", default="")
    parser.add_argument("--fatia", default="1/1", help="i/n: roda só a i-ésima de n fatias das fontes")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--saida", default="")
    args = parser.parse_args()

    api = TestClient(app)
    fontes = api.get("/sources").json()
    fontes = fontes.get("sources", fontes) if isinstance(fontes, dict) else fontes
    if args.fontes:
        wanted = set(args.fontes.split(","))
        fontes = [f for f in fontes if f["source"] in wanted]
    if args.excluir:
        skip = set(args.excluir.split(","))
        fontes = [f for f in fontes if f["source"] not in skip]
    fontes = aplica_fatia(fontes, args.fatia)

    rel = Relatorio()
    t0 = time.monotonic()
    if args.camada == "jobs":
        ALCANCE.sondar()
        rel.registra("(origens)", "sonda de alcance", True, ALCANCE.relatorio())
    if args.camada == "offline":
        camada_offline(api, fontes, rel)
    elif args.camada == "discovery":
        camada_discovery(api, fontes, rel)
    else:
        camada_jobs(api, fontes, rel, args.timeout)

    saida = Path(args.saida or ROOT / "reports" / f"verificacao_{args.camada}_{datetime.now():%Y%m%d_%H%M}.json")
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(rel.linhas, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    avisos = [l for l in rel.linhas if l["ok"] and isinstance(l["detalhe"], dict) and l["detalhe"].get("avisos")]
    print(f"{len(fontes)} fontes, {len(rel.linhas)} verificações, {len(rel.falhas)} falhas, "
          f"{len(avisos)} com aviso, {time.monotonic() - t0:.0f}s -> {saida}")
    for linha in rel.falhas:
        print(linha_de_falha(linha["fonte"], linha["verificacao"], linha["detalhe"]))
    for linha in rel.linhas:
        detalhe = linha["detalhe"]
        if linha["ok"] and isinstance(detalhe, dict) and detalhe.get("aviso_origem"):
            print(f"AVISO  {linha['fonte']:<40} {detalhe['aviso_origem']}")
        if linha["ok"] and isinstance(detalhe, dict) and detalhe.get("segunda_tentativa"):
            print(f"2a     {linha['fonte']:<40} passou na segunda; a primeira: {detalhe.get('primeira_falha')}")
    return 1 if rel.falhas else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(2)
