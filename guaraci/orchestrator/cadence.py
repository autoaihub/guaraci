"""Per-source profile: kind + publication cadence + backfill lower bound.

This is the "config de cadência por fonte" the team asked for. Every registered
source resolves to a :class:`SourceProfile` that tells the orchestrator:

* **kind** — how to discover, run and lay out the source (see :class:`Kind`);
* **cadence** — how often the source publishes, so the updater re-checks on
  that rhythm and pulls whatever is newly available (not one fixed monthly
  sweep for everything);
* **min_year** — the backfill lower bound (``None`` = derive from the schema);
* **auto** — whether the source is swept automatically (NASA needs a lat/lon,
  so it is collected on demand, never in a blind sweep).

Resolution is heuristic (by name, then by transport mode) so it covers all ~88
registered sources without a hand-maintained list. Cadence defaults can be
overridden per source in :data:`CADENCE_OVERRIDES`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Dict, Optional

from guaraci.datasus.ftp.specs import SPECS
from guaraci.orchestrator.model import Cadence, Kind

# Backfill lower bounds for the three bespoke DATASUS systems (the spec-driven
# systems carry their own ``min_year``). Discovery only returns files that
# actually exist, so a conservative floor just bounds the year range object.
_SINAN_MIN_YEAR = 2001
_SIM_MIN_YEAR = 1979
_SIH_MIN_YEAR = 1992
_INMET_MIN_YEAR = 2000
# Piso do backfill mensal do QUALAR autenticado. Cada mês do recorte custa por
# volta de 240 requisições; de 2022 em diante o backfill inteiro fica em uma
# noite. O QUALAR tem série bem mais antiga: basta baixar este piso.
_QUALAR_HORARIO_MIN_YEAR = 2022

# Bancos históricos que a origem não atualiza mais: (primeiro, último) ano.
_FROZEN_YEAR_RANGES: Dict[str, tuple] = {
    "srag_arquivos_2009_2012": (2009, 2012),
    "srag_arquivos_2013_2018": (2013, 2018),
    "enani_2019": (2019, 2019),
    # Pesquisa encerrada: só houve a edição de 2020 (meses 05 a 11).
    "ibge_pnad_covid19": (2020, 2020),
    # PNAD anual com suplemento de saúde: edições de 1998, 2003 e 2008, e a
    # PNAD anual acabou em 2015 sem outro suplemento.
    "ibge_pnad_saude": (1998, 2008),
}

# Leva de outubro/2026: (Kind, Cadence, piso do backfill). Pisos marcados com
# "a confirmar" saíram do levantamento e serão corrigidos pelo executor de
# cada fonte se a origem começar em outro ano.
_NOVAS_FONTES_2026_10: Dict[str, tuple] = {
    "mma_monitorar": (Kind.API_WINDOW, Cadence.ANNUAL, 2022),
    "atencao_primaria_siaps_atendimento_individual": (Kind.API_MONTHLY, Cadence.MONTHLY, 2025),
    "atencao_primaria_siaps_cadastro_individual": (Kind.API_MONTHLY, Cadence.MONTHLY, 2025),
    "vigitel": (Kind.SNAPSHOT, Cadence.ANNUAL, None),
    "ibama_agrotoxicos_comercializacao": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "farmacia_popular_indicadores": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "fns_repasses_fundo_a_fundo": (Kind.API_WINDOW, Cadence.MONTHLY, 2002),
    "siconfi_dca_despesa_funcao": (Kind.API_WINDOW, Cadence.ANNUAL, 2014),
    "inpe_deter_amazonia": (Kind.API_WINDOW, Cadence.MONTHLY, 2016),  # a confirmar
    "inpe_deter_cerrado": (Kind.API_WINDOW, Cadence.MONTHLY, 2018),  # a confirmar
    "inpe_prodes": (Kind.API_WINDOW, Cadence.ANNUAL, 2002),
    # Leva 2
    "prf_acidentes_ocorrencias": (Kind.API_WINDOW, Cadence.MONTHLY, 2007),
    # Leva 3: o INCA libera um ano novo do RHC de uma vez, sem data fixa.
    "inca_rhc": (Kind.API_WINDOW, Cadence.ANNUAL, 1985),
    "prf_acidentes_pessoas": (Kind.API_WINDOW, Cadence.MONTHLY, 2007),
    # RREO é bimestral; MONTHLY garante que cada bimestre novo seja visto.
    "siconfi_rreo_saude": (Kind.API_WINDOW, Cadence.MONTHLY, 2015),
    "siops_indicadores_municipios": (Kind.API_WINDOW, Cadence.ANNUAL, 2000),
    "siops_indicadores_estados": (Kind.API_WINDOW, Cadence.ANNUAL, 2002),
    # Ano novo sai entre julho e agosto; MONTHLY pega a publicação sem esperar um ano.
    "inep_censo_escolar": (Kind.API_WINDOW, Cadence.MONTHLY, 2007),
    "mgdi_samu": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_upa": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_raps": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_emulti": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_academia_saude": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_telessaude": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_saude_bucal": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    # Leva 5: arquivos únicos republicados por cima, sem versão (instantâneo).
    "inpe_area_queimada_biomas": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "pni_cobertura_vacinal_residencia": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_cancer_colo_mama": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_cirurgias_especialistas": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_equidade": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    # Os indicadores das residências saem por ano.
    "mgdi_residencias_saude": (Kind.SNAPSHOT, Cadence.ANNUAL, None),
    "mgdi_rnds": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mgdi_saude_bucal_fluoretacao": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    # O MI Social republica os últimos meses; MONTHLY reconsulta a janela.
    "mds_misocial": (Kind.API_WINDOW, Cadence.MONTHLY, 2003),
    # Leva 6 (onda 1): arquivos, WFS, APIs públicas e fontes estaduais.
    "anvisa_hemoprod": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "anvisa_nucleos_seguranca_paciente": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "anvisa_produtos_saude_registrados": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "anvisa_produtos_saude_modelos": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "anvisa_produtos_irregulares": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "sgb_risco_geologico": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "funai_terras_indigenas": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "funai_aldeias": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "mte_novo_caged_movimentacoes": (Kind.API_MONTHLY, Cadence.MONTHLY, 2020),
    "mte_novo_caged_fora_prazo": (Kind.API_MONTHLY, Cadence.MONTHLY, 2020),
    "mte_novo_caged_exclusoes": (Kind.API_MONTHLY, Cadence.MONTHLY, 2020),
    "mte_rais_estabelecimentos": (Kind.API_WINDOW, Cadence.ANNUAL, 2023),
    "ibama_rapp_emissoes_atmosfericas": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "ibama_rapp_efluentes_liquidos": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "ibama_autos_infracao": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "ibama_termos_embargo": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "senappen_sisdepen": (Kind.API_WINDOW, Cadence.IRREGULAR, 2014),
    "isp_rj_delegacias_mensal": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "isp_rj_municipios_mensal": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "detran_sp_infosiga_sinistros": (Kind.API_WINDOW, Cadence.MONTHLY, 2015),
    "detran_sp_infosiga_pessoas": (Kind.API_WINDOW, Cadence.MONTHLY, 2015),
    "detran_sp_infosiga_veiculos": (Kind.API_WINDOW, Cadence.MONTHLY, 2015),
    "transferegov_transferencias_especiais": (Kind.SNAPSHOT, Cadence.DAILY, None),
    "transferegov_fundo_a_fundo": (Kind.SNAPSHOT, Cadence.DAILY, None),
    "obrasgov_projetos_investimento": (Kind.SNAPSHOT, Cadence.WEEKLY, None),
    "ipeadata_series": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "ipeadata_metadados": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "cvesp_sifilis_congenita": (Kind.API_WINDOW, Cadence.ANNUAL, 2007),
    "cvesp_sifilis_gestante": (Kind.API_WINDOW, Cadence.ANNUAL, 2007),
    "cvesp_sifilis_adquirida": (Kind.API_WINDOW, Cadence.ANNUAL, 2007),
    "cvesp_hiv_gestante": (Kind.API_WINDOW, Cadence.ANNUAL, 2002),
    "cvesp_aids_adulto": (Kind.API_WINDOW, Cadence.ANNUAL, 1980),
    "cvesp_hiv": (Kind.API_WINDOW, Cadence.ANNUAL, 2000),
    "rio_iqar_diario": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    # Leva 6 (onda 2): transferências e despesas da CGU têm zips de poucos MB por mês; as
    # demais fontes da onda com coleta sob pedido estão na cadeia própria de ``profile_for``.
    "cgu_transferencias": (Kind.API_WINDOW, Cadence.MONTHLY, 2014),
    "cgu_despesas_execucao": (Kind.API_WINDOW, Cadence.MONTHLY, 2014),
    "cgu_emendas_parlamentares": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "compras_gov_catmat_saude": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "inep_ideb_municipios": (Kind.SNAPSHOT, Cadence.IRREGULAR, None),
    "mapbiomas_cobertura_municipios": (Kind.SNAPSHOT, Cadence.ANNUAL, None),
    "mapbiomas_vegetacao_secundaria_municipios": (Kind.SNAPSHOT, Cadence.ANNUAL, None),
    # Leva 6 (onda 2, registro em novembro/2026): CKAN federal e estadual, CNPJ e SICOR. As de
    # coleta sob pedido (arquivos de GB) estão na cadeia própria de ``profile_for``.
    "mma_unidades_conservacao": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2018),
    "mma_especies_ameacadas": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2014),
    "inss_cat": (Kind.API_WINDOW, Cadence.MONTHLY, 2023),
    "inss_beneficios_concedidos": (Kind.API_WINDOW, Cadence.MONTHLY, 2023),
    "inss_beneficios_mantidos": (Kind.API_WINDOW, Cadence.MONTHLY, 2023),
    "inss_beneficios_indeferidos": (Kind.API_WINDOW, Cadence.MONTHLY, 2023),
    "senatran_renaest": (Kind.SNAPSHOT, Cadence.MONTHLY, 2018),
    "bndes_desembolsos_mensais": (Kind.SNAPSHOT, Cadence.MONTHLY, 2002),
    "mapa_agrofit": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mapa_sif": (Kind.SNAPSHOT, Cadence.MONTHLY, 2002),
    "mapa_sipeagro": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    # O CNPJ é republicado por competência com o cadastro inteiro: um instantâneo por mês.
    "receita_cnpj_simples": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "receita_cnpj_tabelas": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "recife_dengue": (Kind.API_WINDOW, Cadence.ANNUAL, 2013),
    "recife_chikungunya": (Kind.API_WINDOW, Cadence.ANNUAL, 2015),
    "recife_zika": (Kind.API_WINDOW, Cadence.ANNUAL, 2015),
    "fhemig_indicadores_hospitalares": (Kind.SNAPSHOT, Cadence.MONTHLY, None),
    "mg_hanseniase": (Kind.SNAPSHOT, Cadence.WEEKLY, None),
    "mg_aids_hiv": (Kind.SNAPSHOT, Cadence.WEEKLY, None),
    "mg_tuberculose": (Kind.SNAPSHOT, Cadence.WEEKLY, None),
    "mg_acidentes_transporte": (Kind.SNAPSHOT, Cadence.WEEKLY, 2010),
    "bcb_sicor_custeio_municipio": (Kind.API_WINDOW, Cadence.MONTHLY, 2013),
    "bcb_sicor_investimento_municipio": (Kind.API_WINDOW, Cadence.MONTHLY, 2013),
    "bcb_sicor_comercializacao_uf": (Kind.API_WINDOW, Cadence.MONTHLY, 2013),
}

# Leva 7 (registro em novembro/2026): códigos de referência, SIAB e HIPERDIA, preços do IBGE, histórico
# do MTE, educação, SEADE, SES-GO e inquéritos de saúde. Tupla: tipo, cadência, piso, último ano
# publicado (séries encerradas). Fica antes do ramo ``ibge`` em ``profile_for`` porque as chaves
# ``ibge_*`` não são a pesquisa anual do SIDRA.
_LEVA_7: Dict[str, tuple] = {
    "ibge_localidades_municipios": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "ibge_localidades_distritos": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "sigtap_tabela_unificada": (Kind.SNAPSHOT, Cadence.MONTHLY, 2012, None),
    "cid10_datasus": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "cnae_subclasses": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "cnae_classes": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "tse_municipios_ibge": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "siab_situacao_saude": (Kind.API_WINDOW, Cadence.MONTHLY, 1998, 2015),
    "siab_producao_marcadores": (Kind.API_WINDOW, Cadence.MONTHLY, 1998, 2015),
    "siab_cadastro_familiar": (Kind.API_WINDOW, Cadence.MONTHLY, 1998, 2015),
    "siab_saneamento": (Kind.API_WINDOW, Cadence.MONTHLY, 1998, 2015),
    "hiperdia_cadastro": (Kind.API_WINDOW, Cadence.MONTHLY, 2002, 2013),
    "ibge_ipca_serie": (Kind.API_WINDOW, Cadence.MONTHLY, 1979, None),
    "ibge_inpc_serie": (Kind.API_WINDOW, Cadence.MONTHLY, 1979, None),
    "ibge_ipca15_serie": (Kind.API_WINDOW, Cadence.MONTHLY, 2000, None),
    "ibge_ipca_grupos": (Kind.API_WINDOW, Cadence.MONTHLY, 2006, None),
    "ibge_inpc_grupos": (Kind.API_WINDOW, Cadence.MONTHLY, 2012, None),
    "ibge_ipca15_grupos": (Kind.API_WINDOW, Cadence.MONTHLY, 2012, None),
    "ibge_munic_edicoes": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2018, None),
    "ibge_estadic": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2018, None),
    "ibge_munic_saneamento": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2017, None),
    "ibge_censo2010_amostra": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2010, None),
    "ibge_censo2000_amostra": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2000, None),
    "mte_rais_vinculos_historico": (Kind.API_WINDOW, Cadence.ANNUAL, 1985, 2022),
    "mte_rais_estabelecimentos_historico": (Kind.API_WINDOW, Cadence.ANNUAL, 1985, 2022),
    "mte_caged_antigo": (Kind.API_MONTHLY, Cadence.MONTHLY, 2007, 2019),
    "mte_caged_antigo_ajustes": (Kind.API_MONTHLY, Cadence.MONTHLY, 2002, 2019),
    "inep_taxas_rendimento": (Kind.SNAPSHOT, Cadence.ANNUAL, 2012, None),
    "inep_distorcao_idade_serie": (Kind.SNAPSHOT, Cadence.ANNUAL, 2012, None),
    "inep_adequacao_formacao_docente": (Kind.SNAPSHOT, Cadence.ANNUAL, 2013, None),
    "inep_inse": (Kind.SNAPSHOT, Cadence.ANNUAL, 2019, None),
    "inep_esforco_docente": (Kind.SNAPSHOT, Cadence.ANNUAL, 2013, None),
    "inep_regularidade_docente": (Kind.SNAPSHOT, Cadence.ANNUAL, 2013, None),
    "inep_complexidade_gestao": (Kind.SNAPSHOT, Cadence.ANNUAL, 2013, None),
    "inep_alunos_por_turma": (Kind.SNAPSHOT, Cadence.ANNUAL, 2012, None),
    "inep_horas_aula": (Kind.SNAPSHOT, Cadence.ANNUAL, 2012, None),
    "inep_docentes_curso_superior": (Kind.SNAPSHOT, Cadence.ANNUAL, 2011, None),
    "inep_censo_escolar_matricula": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "inep_censo_escolar_docente": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "inep_censo_escolar_turma": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "inep_censo_escolar_gestor": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "inep_censo_escolar_curso_tecnico": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "inep_ideb_escolas": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2019, None),
    "inep_ideb_brasil_ufs": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2019, None),
    "siconfi_dca_anexos": (Kind.API_WINDOW, Cadence.ANNUAL, 2013, None),
    "siconfi_rreo_anexos": (Kind.API_WINDOW, Cadence.MONTHLY, 2015, None),
    "seade_obitos_sp_serie": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "seade_obitos_sp_ano_corrente": (Kind.SNAPSHOT, Cadence.MONTHLY, 2026, None),
    "seade_nascidos_vivos_sp_serie": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "seade_nascidos_vivos_sp_ano_corrente": (Kind.SNAPSHOT, Cadence.MONTHLY, 2026, None),
    "seade_mortalidade_geral_sp": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "seade_mortalidade_infantil_sp": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "seade_esperanca_vida_sp": (Kind.SNAPSHOT, Cadence.ANNUAL, None, None),
    "seade_fecundidade_sp": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "seade_saude_painel_sp": (Kind.SNAPSHOT, Cadence.ANNUAL, 2010, None),
    "seade_ipvs_2022": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2022, None),
    "seade_ipvs_2010": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2010, None),
    "ses_go_mapa_leitos": (Kind.SNAPSHOT, Cadence.DAILY, None, None),
    "ses_go_dengue": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_zika_chikungunya": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_arboviroses_internacao": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_srag": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_sindrome_gripal": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_mortalidade": (Kind.SNAPSHOT, Cadence.DAILY, None, None),
    "ses_go_hiv_aids": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_sifilis": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_hepatites": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_tuberculose": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_hanseniase": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "ses_go_regulacao_indicadores": (Kind.SNAPSHOT, Cadence.DAILY, None, None),
    "ses_go_oncologia": (Kind.SNAPSHOT, Cadence.WEEKLY, None, None),
    "iarc_ci5_xii": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2013, None),
    "iarc_monografias_classificacoes": (Kind.SNAPSHOT, Cadence.IRREGULAR, None, None),
    "sb_brasil_1986": (Kind.SNAPSHOT, Cadence.IRREGULAR, 1986, None),
    "sb_brasil_1996": (Kind.SNAPSHOT, Cadence.IRREGULAR, 1996, None),
    "sb_brasil_2003": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2003, None),
    "pnds_2006": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2006, None),
    "covitel_2022": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2022, None),
    "covitel_2023": (Kind.SNAPSHOT, Cadence.IRREGULAR, 2023, None),
    "cetic_tic_saude_estabelecimentos": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
    "cetic_tic_domicilios": (Kind.SNAPSHOT, Cadence.ANNUAL, 2025, None),
}

# Chaves da leva 7 de coleta sob pedido (volume, requisições ou WAF): o motivo vai na nota do perfil.
_LEVA_7_SOB_PEDIDO: Dict[str, str] = {
    "ibge_munic_edicoes": "six large xlsx files, one per edition, selected by indicadores - collect on demand, not swept",
    "ibge_censo2010_amostra": "needs ufs, about 1 GB zipped and 10 GB or more as CSV for the whole country - collect on demand, not swept",
    "ibge_censo2000_amostra": "needs ufs, about 0.5 GB zipped for the whole country - collect on demand, not swept",
    "mte_rais_vinculos_historico": "0.3 to 3.2 GB compressed per year, needs anos - collect on demand, not swept",
    "inep_taxas_rendimento": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_distorcao_idade_serie": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_adequacao_formacao_docente": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_esforco_docente": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_regularidade_docente": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_complexidade_gestao": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_alunos_por_turma": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_horas_aula": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_docentes_curso_superior": "school level is hundreds of MB per indicator, select meses=UF or MUN - collect on demand, not swept",
    "inep_censo_escolar_matricula": "downloads the whole 537 MB Censo Escolar 2025 zip on each run - collect on demand, not swept",
    "inep_censo_escolar_docente": "downloads the whole 537 MB Censo Escolar 2025 zip on each run - collect on demand, not swept",
    "inep_censo_escolar_turma": "downloads the whole 537 MB Censo Escolar 2025 zip on each run - collect on demand, not swept",
    "inep_censo_escolar_gestor": "downloads the whole 537 MB Censo Escolar 2025 zip on each run - collect on demand, not swept",
    "inep_censo_escolar_curso_tecnico": "downloads the whole 537 MB Censo Escolar 2025 zip on each run - collect on demand, not swept",
    "inep_ideb_escolas": "spreadsheets of tens of MB per stage - collect on demand, not swept",
    "siconfi_dca_anexos": "about 5.6 thousand requests per year without uf or entes - collect on demand, not swept",
    "siconfi_rreo_anexos": "about 33 thousand requests per year without uf - collect on demand, not swept",
    "ses_go_dengue": "one 196 MB file rewritten whole, and the portal WAF blocks bursts - collect on demand, not swept",
    "ses_go_oncologia": "one 58 MB file rewritten whole, and the portal WAF blocks bursts - collect on demand, not swept",
}

# Leva 8 (registro em dezembro/2026). Mesma tupla da leva 7. O ramo vem antes dos ramos por prefixo
# em ``profile_for``, porque há chaves da leva com o mesmo prefixo de fontes antigas de outro tipo
# (como ``ana_*`` e ``ibge_*``).
_LEVA_8: Dict[str, tuple] = {
    "ine_cv_indicadores": (Kind.SNAPSHOT, Cadence.MONTHLY, 1990, None),
    "oms_gho": (Kind.SNAPSHOT, Cadence.ANNUAL, None, None),
    "banco_mundial_wdi": (Kind.SNAPSHOT, Cadence.ANNUAL, 1960, None),
    "onu_ods": (Kind.SNAPSHOT, Cadence.ANNUAL, 2000, None),
    "era5_ponto": (Kind.API_POINT, Cadence.IRREGULAR, 1940, None),
    "chirps_v3_diario": (Kind.API_POINT, Cadence.MONTHLY, 1981, None),
    "chirps_v3_mensal": (Kind.API_POINT, Cadence.MONTHLY, 1981, None),
    "openaq_arquivo": (Kind.API_POINT, Cadence.IRREGULAR, None, None),
}

# Chaves da leva 8 de coleta sob pedido: o motivo vai na nota do perfil.
_LEVA_8_SOB_PEDIDO: Dict[str, str] = {
    "era5_ponto": "needs latitude and longitude, each block reads the whole globe - collect on demand, not swept",
    "chirps_v3_diario": "needs latitude and longitude - collect on demand, not swept",
    "chirps_v3_mensal": "needs latitude and longitude - collect on demand, not swept",
    "openaq_arquivo": "needs location_ids, the public archive has no station index - collect on demand, not swept",
}

# Edit here to re-tune how often a source is re-checked for new data.
# SISAGUA bulk-file sources publish (at most) monthly/semestral batches on
# the portal; the "opendatasus" mode default (WEEKLY) is tuned for the
# DEMAS/CKAN record APIs and would poll SISAGUA far more often than it ever
# changes. SRAG keeps the WEEKLY default (the "banco vivo" current year is
# republished weekly).
CADENCE_OVERRIDES: Dict[str, Cadence] = {
    "sisagua_controle_mensal_parametros_basicos": Cadence.MONTHLY,
    "sisagua_controle_semestral": Cadence.MONTHLY,
    "sisagua_vigilancia_parametros_basicos": Cadence.MONTHLY,
    "sisagua_tratamento_agua": Cadence.MONTHLY,
    "sisagua_populacao_abastecida": Cadence.MONTHLY,
    "sisagua_controle_mensal_demais_parametros": Cadence.MONTHLY,
    "sisagua_controle_mensal_amostras_fora_do_padrao": Cadence.MONTHLY,
    "sisagua_controle_mensal_plano_amostragem": Cadence.MONTHLY,
    "sisagua_controle_mensal_infraestrutura_operacional": Cadence.MONTHLY,
    "sisagua_vigilancia_demais_parametros": Cadence.MONTHLY,
    "sisagua_vigilancia_cianobacterias_e_cianotoxinas": Cadence.MONTHLY,
    "sisagua_pontos_de_captacao": Cadence.MONTHLY,
    "sisagua_cadastro_carro_pipa_procedencia": Cadence.MONTHLY,
    "sisagua_cadastro_carro_pipa_populacao": Cadence.MONTHLY,
}


@dataclass(frozen=True)
class SourceProfile:
    """Resolved orchestration profile for one registered source."""

    source: str
    kind: Kind
    cadence: Cadence
    min_year: Optional[int] = None
    auto: bool = True
    note: str = ""
    # Último ano publicado de um banco congelado. O update para de reconsultar
    # a fonte depois que esse ano está no ledger.
    max_year: Optional[int] = None

    def with_cadence(self, cadence: Cadence) -> "SourceProfile":
        return replace(self, cadence=cadence)


def profile_for(source: str, mode: str = "") -> SourceProfile:
    """Resolve a :class:`SourceProfile` from a source name and transport mode.

    ``mode`` is the ``DownloadService`` descriptor mode (e.g. ``"datasus ftp"``,
    ``"opendatasus api"``, ``"gov.br crawl"``); it disambiguates the API and
    crawler families that are not enumerable by name.
    """
    name = source.strip().lower()
    mode_l = (mode or "").strip().lower()

    profile: SourceProfile
    if name == "sinan":
        profile = SourceProfile(name, Kind.FTP_SINAN, Cadence.MONTHLY, _SINAN_MIN_YEAR)
    elif name == "sim":
        profile = SourceProfile(name, Kind.FTP_SIM, Cadence.MONTHLY, _SIM_MIN_YEAR)
    elif name == "sih":
        profile = SourceProfile(name, Kind.FTP_SIH, Cadence.MONTHLY, _SIH_MIN_YEAR)
    elif name in SPECS:
        profile = SourceProfile(
            name,
            Kind.FTP_GENERIC,
            Cadence.MONTHLY,
            SPECS[name].min_year,
            max_year=SPECS[name].max_year,
        )
    elif name.startswith("nasa"):
        profile = SourceProfile(
            name,
            Kind.API_POINT,
            Cadence.IRREGULAR,
            None,
            auto=False,
            note="needs latitude/longitude - collect on demand, not swept",
        )
    elif name in ("pni_doses_aplicadas_arquivos", "sisvan_estado_nutricional_arquivos"):
        # Recorte por lista de ``anos`` (não start_year/end_year) e centenas de
        # GB no histórico (PNI ~205 GB comprimidos): coleta sob pedido.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.MONTHLY,
            2020 if name.startswith("pni") else 2008,
            auto=False,
            note="hundreds of GB, selected by anos - collect on demand, not swept",
        )
    elif name == "inpe_sisam":
        # Série parada em 2019 e um zip de 130 a 217 MB por ano (13 a 15 GB em
        # CSV no total), escolhido por lista de ``anos``: coleta sob pedido.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            2000,
            auto=False,
            note="frozen 2000-2019, ~15 GB, selected by anos - collect on demand, not swept",
            max_year=2019,
        )
    elif name == "siscan_csv":
        # ``tabelas`` e ``anos`` obrigatórios e 53 GB no conjunto (a citologia
        # de colo passa de 2 GB por ano): coleta sob pedido, como o PNI por
        # arquivo. O ano novo sai de uma vez, sem data fixa.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            2013,
            auto=False,
            note="~53 GB, selected by tabelas and anos - collect on demand, not swept",
        )
    elif name == "ibge_censo2022_amostra":
        # Edição única, e ``ufs`` é obrigatório (o país inteiro passa de 1 GB
        # zipado e de 8 GB em CSV): coleta sob pedido, por UF.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            2022,
            auto=False,
            note="single 2022 edition, needs ufs - collect on demand, not swept",
            max_year=2022,
        )
    elif name == "mte_rais_vinculos":
        # Mais de 4 GB comprimidos por ano (62 colunas, um vínculo por linha):
        # coleta sob pedido, por ano.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            2023,
            auto=False,
            note="over 4 GB per year compressed, selected by anos - collect on demand, not swept",
        )
    elif name == "mdhc_disque100":
        # ``anos`` obrigatório e de 100 MB a 1,9 GB por semestre: coleta sob
        # pedido, como o PNI por arquivo.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.IRREGULAR,
            2020,
            auto=False,
            note="100 MB to 1.9 GB per semester, needs anos - collect on demand, not swept",
        )
    elif name == "sgb_suscetibilidade":
        # Camadas com mais de 400 mil feições cada: coleta sob pedido.
        profile = SourceProfile(
            name,
            Kind.SNAPSHOT,
            Cadence.IRREGULAR,
            None,
            auto=False,
            note="layers over 400 thousand features - collect on demand, not swept",
        )
    elif name in ("cgu_novo_bolsa_familia", "cgu_bpc"):
        # Um zip de 130 a 365 MB por mês (até 2 GB de CSV): coleta sob pedido, por ano e mês.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.MONTHLY,
            2023 if name == "cgu_novo_bolsa_familia" else 2019,
            auto=False,
            note="130 to 365 MB per month, needs anos - collect on demand, not swept",
        )
    elif name == "pncp_contratacoes":
        # start_date obrigatório e centenas de milhares de contratações por mês.
        profile = SourceProfile(
            name,
            Kind.API_MONTHLY,
            Cadence.MONTHLY,
            2021,
            auto=False,
            note="start_date required, hundreds of thousands of procurements per month - collect on demand, not swept",
        )
    elif name == "mdhc_ligue180":
        # De 50 a 270 MB por semestre; a série terminou em 1S2024 (o serviço passou ao
        # Ministério das Mulheres).
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.IRREGULAR,
            2020,
            auto=False,
            note="50 to 270 MB per semester, needs anos; series ended in 1S2024 - collect on demand, not swept",
            max_year=2024,
        )
    elif name == "ssp_sp_dados_criminais":
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            2022,
            auto=False,
            note="about 200 MB per year and 5 minutes of conversion per semester, needs anos - collect on demand, not swept",
        )
    elif name in ("ibge_censo2022_setores", "ibge_censo2022_renda_responsavel"):
        # Edição única do Censo 2022; o nível padrão (setor) tem centenas de milhares de
        # linhas por tema: coleta sob pedido.
        profile = SourceProfile(
            name,
            Kind.SNAPSHOT,
            Cadence.IRREGULAR,
            None,
            auto=False,
            note="single 2022 edition, sector level by default - collect on demand, not swept",
        )
    elif name in ("ibge_munic", "ibge_projecoes_populacao_2024"):
        # Um arquivo por edição, sem parâmetro obrigatório.
        profile = SourceProfile(name, Kind.SNAPSHOT, Cadence.IRREGULAR, None)
    elif name == "inss_beneficios_cessados":
        # Um zip de até 3 GB por mês (17 colunas, um benefício cessado por linha): coleta sob
        # pedido, por ano e mês.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.MONTHLY,
            2023,
            auto=False,
            note="zip of up to 3 GB per month, needs anos and meses - collect on demand, not swept",
        )
    elif name in (
        "receita_cnpj_estabelecimentos",
        "receita_cnpj_empresas",
        "receita_cnpj_socios",
    ):
        # Cerca de 7,8 GB comprimidos por competência no conjunto, em até dez partes por arquivo.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.MONTHLY,
            2023,
            auto=False,
            note="about 7.8 GB per competencia across the three files, up to ten parts each - collect on demand, not swept",
        )
    elif name == "bndes_operacoes_financiamento":
        # CSV de 1,2 GB das operações indiretas automáticas, republicado por cima.
        profile = SourceProfile(
            name,
            Kind.SNAPSHOT,
            Cadence.MONTHLY,
            2002,
            auto=False,
            note="1.2 GB CSV republished in place - collect on demand, not swept",
        )
    elif name == "poa_gercon_consultas":
        # Um CSV por ano, de centenas de MB (o conjunto passa de 3 GB); anos obrigatório.
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.DAILY,
            2017,
            auto=False,
            note="one CSV per year, about 3.3 GB in all, needs anos - collect on demand, not swept",
        )
    elif name in _LEVA_7:
        kind, cadence, floor, last_year = _LEVA_7[name]
        note = _LEVA_7_SOB_PEDIDO.get(name, "")
        profile = SourceProfile(
            name, kind, cadence, floor, auto=not note, note=note, max_year=last_year
        )
    elif name in _LEVA_8:
        kind, cadence, floor, last_year = _LEVA_8[name]
        note = _LEVA_8_SOB_PEDIDO.get(name, "")
        profile = SourceProfile(
            name, kind, cadence, floor, auto=not note, note=note, max_year=last_year
        )
    elif name.startswith("ana"):
        profile = SourceProfile(
            name,
            Kind.API_POINT,
            Cadence.IRREGULAR,
            None,
            auto=False,
            note="needs station_ids - collect on demand, not swept",
        )
    elif name.startswith("ibge"):
        # Annual IBGE (SIDRA); backfill floor differs per table.
        ibge_floor = {
            "ibge_pib_municipios": 2002,
            "ibge_populacao_idade_sexo": 2022,  # census reference year
            "ibge_nascidos_vivos_rc": 2003,
            "ibge_obitos_rc": 2003,
            "ibge_area_territorial": 2022,  # census reference year, single period
            "ibge_casamentos": 2013,
            "ibge_divorcios": 2014,
            "ibge_saneamento_agua": 2022,  # census reference year, single period
            "ibge_saneamento_esgoto": 2022,  # census reference year, single period
            "ibge_saneamento_lixo": 2022,  # census reference year, single period
            # Microdados de inquérito: só os anos de edição têm arquivo.
            "ibge_pns": 2013,
            "ibge_pense": 2009,
            "ibge_pnadc_visita1": 2012,
            "ibge_pnadc_visita5": 2016,
            "ibge_pnadc_trimestre1": 2023,
            "ibge_pnadc_trimestre2": 2016,
            "ibge_pnadc_trimestre3": 2019,
            "ibge_pnadc_trimestre4": 2016,
            # Censo no SIDRA: só os anos de referência têm dado.
            "ibge_censo_cor_raca_idade_sexo": 2010,
            "ibge_censo_indigena": 2010,
            "ibge_censo_alfabetizacao": 2022,
            "ibge_censo_quilombola": 2022,
            "ibge_censo_adensamento": 2022,
            "ibge_censo_paredes": 2022,
            "ibge_censo_deficiencia": 2022,
            "ibge_pof": 2017,
            # Leva 5: registro civil por residência e Censo 2022 no SIDRA.
            "ibge_obitos_fetais_rc": 2003,
            "ibge_obitos_residencia_rc": 2003,
            "ibge_censo_obitos": 2022,
            "ibge_censo_autismo": 2022,
            "ibge_censo_dificuldade_funcional": 2022,
            # Leva 6: produção agropecuária anual e Censo Agro 2017 / Censo 2022.
            "ibge_pam_lavouras": 1974,
            "ibge_ppm_rebanhos": 1974,
            "ibge_ppm_aquicultura": 2013,
            "ibge_ppm_producao_animal": 1974,
            "ibge_pevs_extracao_vegetal": 1986,
            "ibge_pevs_silvicultura": 1986,
            "ibge_censo_agro_2017_agrotoxicos": 2017,
            "ibge_censo_agro_2017_estabelecimentos": 2017,
            "ibge_censo_agro_2017_produtor": 2017,
            "ibge_censo_rendimento": 2022,
            "ibge_censo_frequencia_escolar": 2022,
            "ibge_censo_fecundidade": 2022,
        }.get(name, 2001)
        # Pesquisa encerrada (PNAD COVID-19, PNAD de saúde): o piso e o teto vêm da tabela de
        # bancos congelados, para o update não reconsultar depois da última edição.
        frozen = _FROZEN_YEAR_RANGES.get(name)
        profile = SourceProfile(
            name,
            Kind.API_WINDOW,
            Cadence.ANNUAL,
            frozen[0] if frozen else ibge_floor,
            max_year=frozen[1] if frozen else None,
        )
    elif name.startswith("inmet"):
        # Annual ZIP per year (all automatic stations); the current year is
        # re-checked by Content-Length since INMET republishes it as more
        # months land (see guaraci/inmet/datasource.py).
        profile = SourceProfile(name, Kind.API_WINDOW, Cadence.ANNUAL, _INMET_MIN_YEAR)
    elif name in _NOVAS_FONTES_2026_10:
        # Leva de outubro/2026. Fica antes do ramo ``inpe`` para que as
        # chaves ``inpe_deter_*``/``inpe_prodes`` não herdem o perfil das
        # queimadas.
        kind, cadence, floor = _NOVAS_FONTES_2026_10[name]
        profile = SourceProfile(name, kind, cadence, floor)
    elif name.startswith("inpe"):
        # INPE Queimadas: annual files (2003+), re-checked monthly since the
        # current year's file is republished as new detections arrive.
        profile = SourceProfile(name, Kind.API_WINDOW, Cadence.MONTHLY, 2003)
    elif name == "cetesb_qualar_horario":
        # Tem histórico e aceita intervalo de datas, então é varrida mês a mês,
        # mas só num recorte fixo (SWEEP_STATIONS x SWEEP_PARAMETERS em
        # guaraci/cetesb/horario.py): o QUALAR responde um par
        # estação/parâmetro por requisição, e a rede inteira seriam 1500
        # chamadas por mês. Sem credencial no ambiente a fonte sai da
        # varredura com o motivo, em vez de gerar uma linha de erro por mês.
        has_credential = bool(
            os.getenv("GUARACI_QUALAR_LOGIN") and os.getenv("GUARACI_QUALAR_SENHA")
        )
        profile = SourceProfile(
            name,
            Kind.API_MONTHLY,
            Cadence.MONTHLY,
            _QUALAR_HORARIO_MIN_YEAR,
            auto=has_credential,
            note=(
                ""
                if has_credential
                else "needs GUARACI_QUALAR_LOGIN/GUARACI_QUALAR_SENHA in the "
                "environment - skipped until the credential is set"
            ),
        )
    elif name == "cetesb_qualar":
        # Janela MÓVEL de 48 horas, sem histórico: o que não for guardado se
        # perde. A varredura diária grava um instantâneo datado; como a janela
        # é o dobro do intervalo, um dia de falha do servidor não abre buraco.
        # A sobreposição entre instantâneos consecutivos é esperada no bronze
        # e se resolve na camada prata, deduplicando por estação/poluente/hora.
        profile = SourceProfile(name, Kind.SNAPSHOT, Cadence.DAILY, None)
    elif name.startswith("cetesb"):
        # Cadastro das estações (com o índice corrente de cada uma). Muda
        # pouco; um instantâneo por mês mantém o histórico de estações ativas
        # para a junção com a série de concentração.
        profile = SourceProfile(name, Kind.SNAPSHOT, Cadence.MONTHLY, None)
    elif name in _cumulative_portal_sources():
        # Arquivo único republicado com o estado atual: um instantâneo por mês
        # guarda a evolução, e pedir por ano baixaria o mesmo arquivo N vezes.
        profile = SourceProfile(name, Kind.SNAPSHOT, Cadence.MONTHLY, None)
    elif name in _FROZEN_YEAR_RANGES:
        first, last = _FROZEN_YEAR_RANGES[name]
        profile = SourceProfile(
            name, Kind.API_WINDOW, Cadence.ANNUAL, first, max_year=last
        )
    elif "anvisa" in mode_l:
        # A ANVISA sobrescreve cada arquivo a cada atualização, sem versão:
        # o histórico só existe guardando cópias. Mensal equilibra o custo
        # (VigiMed soma cerca de 575 MB por cópia) com a resolução temporal.
        profile = SourceProfile(name, Kind.SNAPSHOT, Cadence.MONTHLY, None)
    elif "opendatasus" in mode_l or "demas" in mode_l:
        # Date-window API sources; min_year is read from the schema by the planner.
        profile = SourceProfile(name, Kind.API_WINDOW, Cadence.WEEKLY, None)
    elif "crawl" in mode_l or name in {"snis", "sinisa"}:
        profile = SourceProfile(name, Kind.CRAWLER, Cadence.ANNUAL, None)
    else:
        profile = SourceProfile(
            name,
            Kind.UNKNOWN,
            Cadence.IRREGULAR,
            None,
            auto=False,
            note=f"unrecognised source shape (mode={mode!r}) — skipped by the sweep",
        )

    override = CADENCE_OVERRIDES.get(name)
    if override is not None:
        profile = profile.with_cadence(override)
    return profile


def _cumulative_portal_sources() -> frozenset:
    from guaraci.services.sources.opendatasus_files import CUMULATIVE_SOURCES

    return CUMULATIVE_SOURCES


def sweep_params(source: str) -> Dict[str, object]:
    """Parâmetros fixos que a varredura passa a uma fonte, além das datas.

    Só existe para fontes cujo recorte não sai do schema: hoje, o QUALAR
    autenticado, que exige lista explícita de estações.
    """
    if source == "cetesb_qualar_horario":
        from guaraci.cetesb.horario import SWEEP_PARAMETERS, SWEEP_STATIONS

        return {
            "stations": list(SWEEP_STATIONS),
            "parameters": list(SWEEP_PARAMETERS),
            # Bronze guarda o dado como publicado. A coluna ``validado`` diz
            # o que já passou pela validação da CETESB; filtrar aqui apagaria
            # o mês corrente inteiro.
            "only_validated": False,
        }
    return {}
