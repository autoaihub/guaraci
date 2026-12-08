"""Specs declarativas das fontes padrao do DownloadService, por familia.

Cada modulo importa os adapters/helpers de ``guaraci.services.downloads`` no
topo (mesmo padrao de ``opendatasus_registry``); por isso este pacote so deve
ser importado tardiamente, dentro de ``DownloadService._default_sources``.
"""

from typing import List

from guaraci.services.downloads import DownloadSource
from guaraci.services.sources import (
    ana,
    anvisa,
    arquivos,
    bcb,
    cetesb,
    ckan_estaduais,
    ckan_federal,
    clima_grade,
    datasus_ftp,
    datasus_curated,
    estaduais,
    fns,
    geo_wfs,
    gestao_publica,
    govbr,
    ibge,
    ibge_historico,
    ibge_microdados,
    inca,
    inep,
    inmet,
    inpe,
    internacional,
    ipea,
    mds,
    mma,
    mte,
    mte_historico,
    inpe_terrabrasilis,
    nasa,
    opendatasus,
    opendatasus_files,
    prf,
    receita,
    referencias,
    saude_leva7,
    siaps,
    siops,
    tabnet_saude,
    tesouro,
    trabalho_educacao,
)

__all__ = ["build_default_sources"]


def build_default_sources() -> List[DownloadSource]:
    """Concatena as familias na MESMA ordem historica do literal original.

    A ordem importa: o dedup do registry gerado e a UI dependem dela.
    """
    return [
        *govbr.build_sources(),
        *opendatasus.build_sources(),
        *opendatasus_files.build_sources(),
        *datasus_curated.build_sources(),
        *datasus_ftp.build_sources(),
        *nasa.build_sources(),
        *ibge.build_sources(),
        *inmet.build_sources(),
        *inpe.build_sources(),
        *ana.build_sources(),
        *cetesb.build_sources(),
        *anvisa.build_sources(),
        *mma.build_sources(),
        *siaps.build_sources(),
        *arquivos.build_sources(),
        *tesouro.build_sources(),
        *fns.build_sources(),
        *ibge_microdados.build_sources(),
        *inca.build_sources(),
        *inpe_terrabrasilis.build_sources(),
        *prf.build_sources(),
        *siops.build_sources(),
        *inep.build_sources(),
        *mds.build_sources(),
        *geo_wfs.build_sources(),
        *estaduais.build_sources(),
        *mte.build_sources(),
        *gestao_publica.build_sources(),
        *ipea.build_sources(),
        *ckan_federal.build_sources(),
        *receita.build_sources(),
        *ckan_estaduais.build_sources(),
        *bcb.build_sources(),
        *referencias.build_sources(),
        *tabnet_saude.build_sources(),
        *ibge_historico.build_sources(),
        *mte_historico.build_sources(),
        *trabalho_educacao.build_sources(),
        *saude_leva7.build_sources(),
        *internacional.build_sources(),
        *clima_grade.build_sources(),
    ]
