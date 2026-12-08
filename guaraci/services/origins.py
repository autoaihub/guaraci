"""Servidor de origem de cada base, quando a coleta depende de FTP.

O modo hospedado roda numa rede que pode fechar portas de saída. As bases
servidas por FTP (porta 21) são as primeiras a cair quando isso acontece, e o
mapa abaixo diz, pelo modo da fonte, qual servidor cada uma precisa alcançar.
"""

from __future__ import annotations

from typing import Dict, Optional

FTP_PORT = 21

# Modo da fonte (``SourceDescriptor.mode``) para o servidor FTP que ela usa.
FTP_HOST_BY_MODE: Dict[str, str] = {
    "datasus ftp": "ftp.datasus.gov.br",
    "datasus ftp file": "ftp.datasus.gov.br",
    "datasus ftp csv": "ftp.datasus.gov.br",
    "referencias ftp": "ftp2.datasus.gov.br",
    "mte ftp files": "ftp.mtps.gov.br",
}


def ftp_host(mode: Optional[str]) -> Optional[str]:
    """Servidor FTP de que a fonte depende, ou ``None`` se ela não usa FTP."""
    return FTP_HOST_BY_MODE.get((mode or "").strip().lower())


# Modo da fonte para uma URL leve do servidor HTTP de que ela depende, usada pela
# sonda de saúde das origens (modo hospedado). A URL só precisa responder rápido:
# a sonda mede o tempo de resposta e o código HTTP, não baixa dado. Modo que não
# aparece aqui (ou que usa FTP) fica fora da sonda.
HTTP_PROBE_URL_BY_MODE: Dict[str, str] = {
    "opendatasus api": "https://apidadosabertos.saude.gov.br/",
    "opendatasus files": "https://dadosabertos.saude.gov.br/",
    "ibge api": "https://servicodados.ibge.gov.br/api/v1/localidades/estados/11",
    "referencias json": "https://servicodados.ibge.gov.br/api/v1/localidades/estados/11",
    "ibge microdados": "https://ftp.ibge.gov.br/",
    "ibge files": "https://ftp.ibge.gov.br/",
    "inep files": "https://download.inep.gov.br/",
    "demas s3 files": "https://demas-dados-abertos.s3.amazonaws.com/",
    "anvisa files": "https://dados.anvisa.gov.br/dados/",
    "cgu files": "https://dadosabertos-download.cgu.gov.br/",
    "ibama files": "https://stibamadadosabertosprd.blob.core.windows.net/",
    "receita webdav files": "https://arquivos.receitafederal.gov.br/",
    "geo wfs": "https://geoserver.funai.gov.br/geoserver/web/",
    "inpe terrabrasilis wfs": "https://terrabrasilis.dpi.inpe.br/geoserver/web/",
    "siconfi api": "https://apidatalake.tesouro.gov.br/docs/siconfi/",
    "sicor odata": "https://olinda.bcb.gov.br/olinda/servico/SICOR/versao/v2/odata/",
    "detran sp files": "https://infosiga.detran.sp.gov.br/",
    "cetic files": "https://cetic.br/",
    "covitel files": "https://d25b3ziafo7gx4.cloudfront.net/",
    "iarc files": "https://gco.iarc.who.int/",
    "mapbiomas files": "https://brasil.mapbiomas.org/",
    "mdhc files": "https://www.gov.br/mdh/pt-br/",
    "senappen files": "https://www.gov.br/senappen/pt-br/",
    "isp rj files": "https://www.ispdados.rj.gov.br/",
    "ssp sp files": "https://www.ssp.sp.gov.br/",
    "pnds files": "https://bvsms.saude.gov.br/",
    "saude bucal files": "https://www.gov.br/saude/pt-br/",
    "ipeadata api": "http://www.ipeadata.gov.br/api/odata4/",
    "siaps api": "https://apidadosabertos.saude.gov.br/",
    "gov.br crawl": "https://www.gov.br/",
    "transferegov api": "https://api.transferegov.gestao.gov.br/",
    "ana hidro api": "https://www.ana.gov.br/hidrowebservice/",
    "compras api": "https://dadosabertos.compras.gov.br/",
    "fns files": "https://portalfns.saude.gov.br/",
    "inca rhc zip": "https://app.inca.gov.br/RHCWeb/",
    "inmet portal zip": "https://portal.inmet.gov.br/",
    "mds solr": "https://aplicacoes.mds.gov.br/",
    "mma ckan files": "https://dados.mma.gov.br/api/3/action/status_show",
    "nasa power api": "https://power.larc.nasa.gov/",
    "obrasgov api": "https://api.obrasgov.gestao.gov.br/",
    "pncp api": "https://pncp.gov.br/",
    "svs files": "https://www.gov.br/saude/pt-br/",
    "cvesp tabnet": "https://tabnetcve.saude.sp.gov.br/",
    "siab tabnet": "http://tabnet.datasus.gov.br/",
    "siops tabnet": "http://siops-asp.datasus.gov.br/",
    "hiperdia tabnet": "http://tabnet.datasus.gov.br/",
    "inpe files": "https://dataserver-coids.inpe.br/",
    "inpe queimadas api": "https://dataserver-coids.inpe.br/",
    "arcgis rest": "https://pgeo3.rio.rj.gov.br/arcgis/rest/services",
}


def _ckan_probe_urls() -> Dict[str, str]:
    """Chave de cada fonte CKAN para a URL ``status_show`` do portal dela."""
    from guaraci.ckan.estaduais import CKAN_ESTADUAIS
    from guaraci.ckan.federal import CKAN_FEDERAL

    urls: Dict[str, str] = {}
    for registry in (CKAN_FEDERAL, CKAN_ESTADUAIS):
        for key, spec in registry.items():
            urls[key] = spec.base_url.rstrip("/") + "/status_show"
    return urls


def http_probe_targets(sources: Dict[str, Optional[str]]) -> Dict[str, str]:
    """Fonte para a URL de sonda, dado o mapa fonte -> modo.

    Fonte CKAN usa o portal dela; as demais usam o mapa por modo. Quem depende
    de FTP ou não tem URL conhecida fica de fora.
    """
    try:
        ckan = _ckan_probe_urls()
    except Exception:  # noqa: BLE001 - catálogo CKAN ausente não derruba o servidor
        ckan = {}
    targets: Dict[str, str] = {}
    for source, mode in sources.items():
        if ftp_host(mode):
            continue
        url = ckan.get(source) or HTTP_PROBE_URL_BY_MODE.get((mode or "").strip().lower())
        if url:
            targets[source] = url
    return targets
