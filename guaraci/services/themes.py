"""Vocabulário controlado de temas e o mapa fonte -> temas.

O Guaraci registra mais de cem fontes. Saber QUE a plataforma tem um dado não
é o mesmo que saber ONDE ele está: quem procura "dados de câncer" não adivinha
que a resposta mora nos grupos ``AQ``/``AR`` do SIA, nos grupos ``CC``/``CM``
do SISCAN e num recorte de CID no SIM. Este módulo é a camada que responde
essa pergunta.

Duas decisões de projeto sustentam o arquivo:

1. **Mapa central, não campo espalhado.** Os temas NÃO são declarados em cada
   ``SourceDescriptor`` construído em ``guaraci/services/sources/*.py``. Ficam
   todos aqui, num único lugar auditável, e são acoplados ao descriptor na
   leitura (``DownloadService.list_sources``). Assim a pergunta "quais fontes
   têm dado de oncologia?" se responde lendo um dicionário, e não varrendo dez
   módulos.
2. **Regras por prefixo para as famílias geradas.** As fontes OpenDataSUS são
   geradas a partir do Swagger DEMAS e crescem sozinhas. Mapeá-las uma a uma
   criaria um arquivo que nasce desatualizado, então famílias inteiras
   (``sisagua_*``, ``saude_indigena_*``, ``atencao_primaria_*``) caem em
   regras de prefixo. O mapa explícito tem precedência sobre o prefixo.

Um tema é uma etiqueta grossa, boa para navegar. Um recorte fino, com os
parâmetros certos por fonte, é um *preset*: ver :mod:`guaraci.services.presets`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Tuple

__all__ = [
    "Theme",
    "THEMES",
    "theme_slugs",
    "themes_for",
    "sources_by_theme",
    "unknown_theme_slugs",
]


@dataclass(frozen=True)
class Theme:
    """Um eixo temático pelo qual o catálogo de fontes pode ser navegado."""

    slug: str
    label: str
    description: str

    def to_dict(self) -> Dict[str, str]:
        return {"slug": self.slug, "label": self.label, "description": self.description}


# Ordem = ordem de exibição na UI e no CLI. Mantida por afinidade temática
# (assistência, depois eventos vitais, depois determinantes, depois gestão),
# não alfabética, porque a lista é lida por humano procurando um assunto.
_THEME_LIST: Tuple[Theme, ...] = (
    Theme(
        "oncologia",
        "Oncologia",
        "Rastreamento, diagnóstico, tratamento e mortalidade por câncer.",
    ),
    Theme(
        "materno_infantil",
        "Materno-infantil",
        "Gestação, pré-natal, parto e saúde da criança.",
    ),
    Theme(
        "natalidade",
        "Natalidade e registro civil",
        "Nascidos vivos e demais eventos de registro civil.",
    ),
    Theme(
        "mortalidade",
        "Mortalidade",
        "Óbitos por causa, local e características do falecido.",
    ),
    Theme(
        "vigilancia_epidemiologica",
        "Vigilância epidemiológica",
        "Notificação compulsória, arboviroses, síndromes respiratórias e surtos.",
    ),
    Theme(
        "imunizacao",
        "Imunização",
        "Doses aplicadas, insumos de vacinação e eventos adversos pós-vacinação.",
    ),
    Theme(
        "assistencia_hospitalar",
        "Assistência hospitalar",
        "Internações, leitos e produção hospitalar.",
    ),
    Theme(
        "assistencia_ambulatorial",
        "Assistência ambulatorial",
        "Produção ambulatorial, APAC e procedimentos de média e alta complexidade.",
    ),
    Theme(
        "atencao_primaria",
        "Atenção primária",
        "Atenção básica, Previne Brasil e provimento de profissionais.",
    ),
    Theme(
        "estabelecimentos",
        "Estabelecimentos e infraestrutura",
        "Cadastro de serviços de saúde, tipos de unidade e regionalização.",
    ),
    Theme(
        "forca_trabalho",
        "Força de trabalho",
        "Profissionais de saúde, vínculos e formação.",
    ),
    Theme(
        "medicamentos",
        "Medicamentos e insumos",
        "Estoque, distribuição e assistência farmacêutica.",
    ),
    Theme(
        "nutricao",
        "Alimentação e nutrição",
        "Estado nutricional e vigilância alimentar.",
    ),
    Theme(
        "saude_indigena",
        "Saúde indígena",
        "Subsistema de atenção à saúde indígena (SESAI/SIASI).",
    ),
    Theme(
        "saneamento",
        "Saneamento e água",
        "Abastecimento, esgotamento, resíduos e qualidade da água para consumo.",
    ),
    Theme(
        "ambiente_clima",
        "Ambiente e clima",
        "Meteorologia, hidrologia, queimadas e séries ambientais.",
    ),
    Theme(
        "qualidade_ar",
        "Qualidade do ar",
        "Concentração de poluentes atmosféricos em estações de monitoramento.",
    ),
    Theme(
        "socioeconomico",
        "Demografia e socioeconômico",
        "População, território, renda e denominadores para cálculo de taxas.",
    ),
    Theme(
        "economia_saude",
        "Economia da saúde",
        "Orçamento, custos e preços no setor saúde.",
    ),
    Theme(
        "vigilancia_sanitaria",
        "Vigilância sanitária",
        "Farmacovigilância, tecnovigilância, hemovigilância e registro de produtos.",
    ),
    Theme(
        "saude_trabalhador",
        "Saúde do trabalhador",
        "Vínculos e movimentações de emprego formal, exposição ocupacional e agrotóxicos.",
    ),
    Theme(
        "seguranca_publica",
        "Segurança pública",
        "Violência, criminalidade, denúncias de violações de direitos e sistema prisional.",
    ),
    Theme(
        "transito",
        "Trânsito",
        "Sinistros, pessoas e veículos envolvidos em acidentes de trânsito.",
    ),
    Theme(
        "agropecuaria",
        "Agropecuária",
        "Lavouras, rebanhos, aquicultura, extração vegetal e censo agropecuário.",
    ),
    Theme(
        "conservacao_territorio",
        "Conservação e território",
        "Terras indígenas, risco geológico, fiscalização ambiental e uso do solo.",
    ),
    Theme(
        "trabalho_renda",
        "Trabalho e renda",
        "Emprego formal (CAGED, RAIS), rendimento e demais fontes do mercado de trabalho.",
    ),
    Theme(
        "atividade_economica",
        "Atividade econômica",
        "Cadastro de empresas e estabelecimentos (CNPJ) e financiamento de atividades produtivas.",
    ),
    Theme(
        "educacao",
        "Educação",
        "Indicadores educacionais, Censo Escolar e IDEB, por escola, município e UF.",
    ),
    Theme(
        "investimento_publico",
        "Investimento público",
        "Transferências, obras e demais gastos federais com investimento.",
    ),
    Theme(
        "gestao",
        "Gestão, ciência e tecnologia",
        "Ouvidoria, avaliação de tecnologias, pesquisa e demais temas de gestão.",
    ),
    Theme(
        "referencias",
        "Tabelas de referência",
        "Tabelas oficiais de códigos (municípios, CID, CNAE, procedimentos do SUS) para cruzar bases.",
    ),
    Theme(
        "internacional",
        "Comparação internacional",
        "Indicadores de saúde, população e desenvolvimento de Cabo Verde e do Brasil, de institutos nacionais e organismos multilaterais, para comparar países.",
    ),
)

THEMES: Mapping[str, Theme] = {theme.slug: theme for theme in _THEME_LIST}


def theme_slugs() -> Tuple[str, ...]:
    """Slugs válidos, na ordem de exibição."""
    return tuple(THEMES)


# --- Mapa explícito ---------------------------------------------------------
#
# Fontes curadas à mão. Uma fonte pode ter vários temas, e isso é proposital:
# o SIM responde tanto a "mortalidade" quanto a "oncologia", porque é por ele
# que se chega à mortalidade por neoplasia. Uma fonte aparecer sob um tema
# significa "aqui tem dado desse assunto", não "esta fonte é só sobre isso".

_EXPLICIT: Mapping[str, Tuple[str, ...]] = {
    # DATASUS FTP
    "sim": ("mortalidade", "oncologia"),
    "sim_obitos_fetais": ("mortalidade", "materno_infantil"),
    "sinasc": ("natalidade", "materno_infantil"),
    "sinan": ("vigilancia_epidemiologica",),
    "sih": ("assistencia_hospitalar", "oncologia"),
    "sia": ("assistencia_ambulatorial", "oncologia"),
    "cnes": ("estabelecimentos", "forca_trabalho"),
    "pni": ("imunizacao",),
    "ciha": ("assistencia_hospitalar", "assistencia_ambulatorial"),
    "cih": ("assistencia_hospitalar",),
    "siscan": ("oncologia",),
    "sisprenatal": ("materno_infantil",),
    "resp": ("vigilancia_epidemiologica", "materno_infantil"),
    "pce": ("vigilancia_epidemiologica",),
    "painel_oncologia": ("oncologia", "assistencia_ambulatorial"),
    "inca_rhc": ("oncologia", "assistencia_hospitalar"),
    # OpenDataSUS DEMAS, curadas
    "dengue": ("vigilancia_epidemiologica",),
    "chikungunya": ("vigilancia_epidemiologica",),
    "zikavirus": ("vigilancia_epidemiologica",),
    "febre_amarela": ("vigilancia_epidemiologica",),
    "mpox": ("vigilancia_epidemiologica",),
    "srag_demas": ("vigilancia_epidemiologica",),
    "srag_arquivos": ("vigilancia_epidemiologica",),
    "srag_arquivos_2009_2012": ("vigilancia_epidemiologica",),
    "srag_arquivos_2013_2018": ("vigilancia_epidemiologica",),
    "sesai_tuberculose": ("saude_indigena", "vigilancia_epidemiologica"),
    "enani_2019": ("nutricao",),
    "sindrome_gripal_leve": ("vigilancia_epidemiologica",),
    "esavi": ("imunizacao", "vigilancia_epidemiologica"),
    "doses_aplicadas_pni": ("imunizacao",),
    "sisvan_estado_nutricional": ("nutricao",),
    "sisvan_estado_nutricional_arquivos": ("nutricao",),
    "pni_doses_aplicadas_arquivos": ("imunizacao",),
    "macrorregiao_e_regiao_de_saude_municipio": ("estabelecimentos",),
    "daf_estoque_medicamentos_bnafar_horus": ("medicamentos",),
    "outros_temas_ced": ("gestao",),
    # ANVISA, arquivos de dados abertos
    "anvisa_vigimed_notificacoes": ("vigilancia_sanitaria", "medicamentos"),
    "anvisa_vigimed_medicamentos": ("vigilancia_sanitaria", "medicamentos"),
    "anvisa_vigimed_reacoes": ("vigilancia_sanitaria", "medicamentos"),
    "anvisa_tecnovigilancia": ("vigilancia_sanitaria",),
    "anvisa_hemovigilancia": ("vigilancia_sanitaria", "assistencia_hospitalar"),
    "anvisa_medicamentos_registrados": ("medicamentos", "vigilancia_sanitaria"),
    "anvisa_cmed_precos": ("economia_saude", "medicamentos"),
    "anvisa_cmed_precos_governo": ("economia_saude", "medicamentos"),
    "educacao_em_saude_pvc": ("forca_trabalho", "gestao"),
    "prevencao_e_promocao_distribuicao_epi_insumo": ("medicamentos",),
    "vacinacao_sistema_de_informacao_de_insumos_estrategicos": (
        "imunizacao",
        "medicamentos",
    ),
    "vigilancia_e_meio_ambiente_sistema_de_informacao_sobre_mortalidade": (
        "mortalidade",
    ),
    "vigilancia_e_meio_ambiente_sistema_de_informacao_sobre_nascidos_vivos": (
        "natalidade",
        "materno_infantil",
    ),
    # gov.br crawl
    "snis": ("saneamento",),
    "sinisa": ("saneamento",),
    # IBGE
    "ibge_populacao": ("socioeconomico",),
    "ibge_populacao_idade_sexo": ("socioeconomico",),
    "ibge_pib_municipios": ("socioeconomico", "economia_saude"),
    "ibge_area_territorial": ("socioeconomico",),
    "ibge_nascidos_vivos_rc": ("natalidade", "socioeconomico"),
    "ibge_obitos_rc": ("mortalidade", "socioeconomico"),
    "ibge_casamentos": ("socioeconomico",),
    "ibge_divorcios": ("socioeconomico",),
    "ibge_saneamento_agua": ("saneamento", "socioeconomico"),
    "ibge_saneamento_esgoto": ("saneamento", "socioeconomico"),
    "ibge_saneamento_lixo": ("saneamento", "socioeconomico"),
    # Ambiental
    "nasa_power": ("ambiente_clima",),
    "nasa_firms": ("ambiente_clima",),
    "nasa_gpm": ("ambiente_clima",),
    "inmet_estacoes": ("ambiente_clima",),
    "inpe_queimadas": ("ambiente_clima",),
    "ana_hidro": ("ambiente_clima", "saneamento"),
    "cetesb_qualar": ("qualidade_ar", "ambiente_clima"),
    "cetesb_estacoes": ("qualidade_ar", "ambiente_clima"),
    "cetesb_qualar_horario": ("qualidade_ar", "ambiente_clima"),
    # Leva de outubro/2026 (o SIAPS cai na regra de prefixo atencao_primaria_)
    "mma_monitorar": ("qualidade_ar", "ambiente_clima"),
    "vigitel": ("vigilancia_epidemiologica", "nutricao"),
    "ibama_agrotoxicos_comercializacao": ("ambiente_clima", "vigilancia_sanitaria"),
    "farmacia_popular_indicadores": ("medicamentos", "atencao_primaria"),
    "fns_repasses_fundo_a_fundo": ("economia_saude", "gestao"),
    "siconfi_dca_despesa_funcao": ("economia_saude", "gestao"),
    "ibge_pns": ("vigilancia_epidemiologica", "socioeconomico"),
    "ibge_pense": ("vigilancia_epidemiologica", "nutricao"),
    "ibge_pof": ("nutricao", "socioeconomico", "economia_saude"),
    "inpe_deter_amazonia": ("ambiente_clima",),
    "inpe_deter_cerrado": ("ambiente_clima",),
    "inpe_prodes": ("ambiente_clima",),
    # Leva 2 de outubro/2026
    "ibge_censo_cor_raca_idade_sexo": ("socioeconomico",),
    "ibge_censo_alfabetizacao": ("socioeconomico",),
    "ibge_censo_indigena": ("socioeconomico", "saude_indigena"),
    "ibge_censo_quilombola": ("socioeconomico",),
    "ibge_censo_adensamento": ("socioeconomico", "saneamento"),
    "ibge_censo_paredes": ("socioeconomico", "saneamento"),
    "ibge_censo_deficiencia": ("socioeconomico",),
    "ibge_pnadc_visita1": ("socioeconomico", "saneamento"),
    "ibge_pnadc_visita5": ("socioeconomico",),
    "ibge_pnadc_trimestre1": ("imunizacao", "vigilancia_epidemiologica", "socioeconomico"),
    "ibge_pnadc_trimestre2": ("socioeconomico", "materno_infantil"),
    "ibge_pnadc_trimestre3": ("socioeconomico",),
    "ibge_pnadc_trimestre4": ("socioeconomico", "nutricao"),
    "inep_censo_escolar": ("socioeconomico", "saneamento", "educacao"),
    "mgdi_samu": ("assistencia_hospitalar",),
    "mgdi_upa": ("assistencia_hospitalar",),
    "mgdi_raps": ("assistencia_ambulatorial",),
    "mgdi_emulti": ("atencao_primaria",),
    "mgdi_academia_saude": ("atencao_primaria",),
    "mgdi_saude_bucal": ("atencao_primaria",),
    "mgdi_telessaude": ("atencao_primaria",),
    "prf_acidentes_ocorrencias": ("mortalidade", "vigilancia_epidemiologica"),
    "prf_acidentes_pessoas": ("mortalidade", "vigilancia_epidemiologica"),
    "siconfi_rreo_saude": ("economia_saude", "gestao"),
    "siops_indicadores_municipios": ("economia_saude", "gestao"),
    "siops_indicadores_estados": ("economia_saude", "gestao"),
    "vigilancia_e_meio_ambiente_svsa_populacao_residente": ("socioeconomico",),
    # Leva 5 de outubro/2026. Sem tema próprio para equidade, saúde bucal, RNDS
    # ou cirurgia eletiva: cada uma vai para o tema existente mais próximo.
    "esus_notifica_chagas_cronica": ("vigilancia_epidemiologica",),
    "ibge_censo2022_amostra": ("socioeconomico", "mortalidade", "materno_infantil"),
    "ibge_censo_autismo": ("socioeconomico",),
    "ibge_censo_dificuldade_funcional": ("socioeconomico",),
    "ibge_censo_obitos": ("mortalidade", "materno_infantil", "socioeconomico"),
    "ibge_obitos_fetais_rc": ("mortalidade", "materno_infantil", "socioeconomico"),
    "ibge_obitos_residencia_rc": ("mortalidade", "socioeconomico"),
    "ibge_pnad_covid19": ("vigilancia_epidemiologica", "socioeconomico"),
    "inpe_area_queimada_biomas": ("ambiente_clima",),
    "inpe_sisam": ("qualidade_ar", "ambiente_clima"),
    "mgdi_cancer_colo_mama": ("oncologia", "atencao_primaria"),
    "mgdi_cirurgias_especialistas": ("assistencia_hospitalar",),
    "mgdi_equidade": ("saude_indigena", "gestao"),
    "mgdi_residencias_saude": ("forca_trabalho",),
    "mgdi_rnds": ("gestao",),
    "mgdi_saude_bucal_fluoretacao": ("atencao_primaria", "saneamento"),
    "pni_cobertura_vacinal_residencia": ("imunizacao",),
    "ibge_pnad_saude": ("vigilancia_epidemiologica", "socioeconomico"),
    "mds_misocial": ("socioeconomico", "materno_infantil", "imunizacao", "nutricao"),
    "siscan_csv": ("oncologia",),
    # Leva 6 (onda 1) de outubro/2026.
    "ibge_pam_lavouras": ("agropecuaria",),
    "ibge_ppm_rebanhos": ("agropecuaria",),
    "ibge_ppm_producao_animal": ("agropecuaria",),
    "ibge_pevs_silvicultura": ("agropecuaria",),
    "ibge_ppm_aquicultura": ("agropecuaria",),
    "ibge_pevs_extracao_vegetal": ("agropecuaria", "conservacao_territorio"),
    "ibge_censo_agro_2017_agrotoxicos": ("agropecuaria", "saude_trabalhador"),
    "ibge_censo_agro_2017_estabelecimentos": ("agropecuaria",),
    "ibge_censo_agro_2017_produtor": ("agropecuaria", "socioeconomico"),
    "ibge_censo_rendimento": ("socioeconomico", "trabalho_renda"),
    "ibge_censo_frequencia_escolar": ("socioeconomico",),
    "ibge_censo_fecundidade": ("socioeconomico", "materno_infantil", "natalidade"),
    "sim_obitos_exterior": ("mortalidade",),
    "anvisa_hemoprod": ("vigilancia_sanitaria", "assistencia_hospitalar"),
    "anvisa_nucleos_seguranca_paciente": ("vigilancia_sanitaria",),
    "anvisa_produtos_saude_registrados": ("vigilancia_sanitaria",),
    "anvisa_produtos_saude_modelos": ("vigilancia_sanitaria",),
    "anvisa_produtos_irregulares": ("vigilancia_sanitaria",),
    "sgb_risco_geologico": ("conservacao_territorio", "ambiente_clima"),
    "sgb_suscetibilidade": ("conservacao_territorio", "ambiente_clima"),
    "funai_terras_indigenas": ("saude_indigena", "conservacao_territorio"),
    "funai_aldeias": ("saude_indigena", "conservacao_territorio"),
    "mte_novo_caged_movimentacoes": ("trabalho_renda", "saude_trabalhador"),
    "mte_novo_caged_fora_prazo": ("trabalho_renda", "saude_trabalhador"),
    "mte_novo_caged_exclusoes": ("trabalho_renda", "saude_trabalhador"),
    "mte_rais_vinculos": ("trabalho_renda", "forca_trabalho"),
    "mte_rais_estabelecimentos": ("trabalho_renda", "forca_trabalho"),
    "ibama_rapp_emissoes_atmosfericas": ("qualidade_ar", "conservacao_territorio"),
    "ibama_rapp_efluentes_liquidos": ("saneamento", "conservacao_territorio"),
    "ibama_autos_infracao": ("conservacao_territorio",),
    "ibama_termos_embargo": ("conservacao_territorio",),
    "mdhc_disque100": ("seguranca_publica",),
    "senappen_sisdepen": ("seguranca_publica",),
    "isp_rj_delegacias_mensal": ("seguranca_publica",),
    "isp_rj_municipios_mensal": ("seguranca_publica",),
    "detran_sp_infosiga_sinistros": ("transito", "mortalidade"),
    "detran_sp_infosiga_pessoas": ("transito", "mortalidade"),
    "detran_sp_infosiga_veiculos": ("transito",),
    "transferegov_transferencias_especiais": ("investimento_publico", "gestao"),
    "transferegov_fundo_a_fundo": ("investimento_publico", "gestao", "economia_saude"),
    "obrasgov_projetos_investimento": ("investimento_publico",),
    "ipeadata_series": ("socioeconomico", "seguranca_publica"),
    "ipeadata_metadados": ("socioeconomico",),
    "cvesp_sifilis_congenita": ("vigilancia_epidemiologica", "materno_infantil"),
    "cvesp_sifilis_gestante": ("vigilancia_epidemiologica", "materno_infantil"),
    "cvesp_hiv_gestante": ("vigilancia_epidemiologica", "materno_infantil"),
    "cvesp_sifilis_adquirida": ("vigilancia_epidemiologica",),
    "cvesp_aids_adulto": ("vigilancia_epidemiologica",),
    "cvesp_hiv": ("vigilancia_epidemiologica",),
    "rio_iqar_diario": ("qualidade_ar", "ambiente_clima"),
    # Leva 6 (onda 2) de novembro/2026.
    "cgu_novo_bolsa_familia": ("socioeconomico", "investimento_publico"),
    "cgu_bpc": ("socioeconomico", "investimento_publico"),
    "cgu_despesas_execucao": ("investimento_publico", "gestao"),
    "cgu_emendas_parlamentares": ("investimento_publico", "gestao"),
    "cgu_transferencias": ("investimento_publico", "gestao"),
    "compras_gov_catmat_saude": ("economia_saude", "gestao"),
    "pncp_contratacoes": ("investimento_publico", "gestao"),
    "ibge_censo2022_setores": ("socioeconomico",),
    "ibge_censo2022_renda_responsavel": ("socioeconomico", "trabalho_renda"),
    "ibge_munic": ("socioeconomico", "gestao"),
    "ibge_projecoes_populacao_2024": ("socioeconomico", "natalidade", "mortalidade"),
    "inep_ideb_municipios": ("socioeconomico", "educacao"),
    "mapbiomas_cobertura_municipios": ("conservacao_territorio", "ambiente_clima", "agropecuaria"),
    "mapbiomas_vegetacao_secundaria_municipios": ("conservacao_territorio", "ambiente_clima"),
    "mdhc_ligue180": ("seguranca_publica",),
    "ssp_sp_dados_criminais": ("seguranca_publica",),
    # Leva 6 (onda 2, registro em novembro/2026): CKAN federal e estadual, CNPJ e SICOR.
    "mma_unidades_conservacao": ("conservacao_territorio",),
    "mma_especies_ameacadas": ("conservacao_territorio",),
    "inss_cat": ("saude_trabalhador",),
    "inss_beneficios_concedidos": ("saude_trabalhador", "socioeconomico"),
    "inss_beneficios_mantidos": ("saude_trabalhador", "socioeconomico"),
    "inss_beneficios_cessados": ("saude_trabalhador",),
    "inss_beneficios_indeferidos": ("saude_trabalhador",),
    "senatran_renaest": ("transito", "mortalidade"),
    "bndes_operacoes_financiamento": ("atividade_economica", "investimento_publico"),
    "bndes_desembolsos_mensais": ("atividade_economica",),
    "mapa_agrofit": ("agropecuaria", "vigilancia_sanitaria"),
    "mapa_sif": ("agropecuaria", "vigilancia_sanitaria"),
    "mapa_sipeagro": ("agropecuaria", "vigilancia_sanitaria"),
    "receita_cnpj_estabelecimentos": ("atividade_economica", "estabelecimentos"),
    "receita_cnpj_empresas": ("atividade_economica",),
    "receita_cnpj_socios": ("atividade_economica",),
    "receita_cnpj_simples": ("atividade_economica",),
    "receita_cnpj_tabelas": ("atividade_economica",),
    "recife_dengue": ("vigilancia_epidemiologica",),
    "recife_chikungunya": ("vigilancia_epidemiologica",),
    "recife_zika": ("vigilancia_epidemiologica",),
    "poa_gercon_consultas": ("assistencia_ambulatorial", "gestao"),
    "fhemig_indicadores_hospitalares": ("assistencia_hospitalar",),
    "mg_hanseniase": ("vigilancia_epidemiologica",),
    "mg_aids_hiv": ("vigilancia_epidemiologica",),
    "mg_tuberculose": ("vigilancia_epidemiologica",),
    "mg_acidentes_transporte": ("vigilancia_epidemiologica", "mortalidade", "transito"),
    "bcb_sicor_custeio_municipio": ("agropecuaria",),
    "bcb_sicor_investimento_municipio": ("agropecuaria", "investimento_publico"),
    "bcb_sicor_comercializacao_uf": ("agropecuaria",),
    # Leva 7 (registro em novembro/2026): códigos de referência, SIAB e HIPERDIA, preços do IBGE,
    # histórico do MTE, educação, SEADE, SES-GO e inquéritos de saúde.
    "ibge_localidades_municipios": ("referencias", "socioeconomico"),
    "ibge_localidades_distritos": ("referencias", "socioeconomico"),
    "sigtap_tabela_unificada": ("referencias", "assistencia_ambulatorial", "assistencia_hospitalar"),
    "cid10_datasus": ("referencias",),
    "cnae_subclasses": ("referencias", "atividade_economica"),
    "cnae_classes": ("referencias", "atividade_economica"),
    "tse_municipios_ibge": ("referencias", "socioeconomico"),
    "siab_situacao_saude": ("atencao_primaria",),
    "siab_producao_marcadores": ("atencao_primaria",),
    "siab_cadastro_familiar": ("atencao_primaria",),
    "siab_saneamento": ("atencao_primaria",),
    "hiperdia_cadastro": ("atencao_primaria", "assistencia_ambulatorial"),
    "ibge_ipca_serie": ("socioeconomico",),
    "ibge_inpc_serie": ("socioeconomico",),
    "ibge_ipca15_serie": ("socioeconomico",),
    "ibge_ipca_grupos": ("socioeconomico",),
    "ibge_inpc_grupos": ("socioeconomico",),
    "ibge_ipca15_grupos": ("socioeconomico",),
    "ibge_munic_edicoes": ("socioeconomico",),
    "ibge_estadic": ("socioeconomico",),
    "ibge_munic_saneamento": ("saneamento", "socioeconomico"),
    "ibge_censo2010_amostra": ("socioeconomico", "saneamento"),
    "ibge_censo2000_amostra": ("socioeconomico", "saneamento"),
    "mte_rais_vinculos_historico": ("trabalho_renda", "forca_trabalho"),
    "mte_rais_estabelecimentos_historico": ("trabalho_renda", "forca_trabalho"),
    "mte_caged_antigo": ("trabalho_renda", "saude_trabalhador"),
    "mte_caged_antigo_ajustes": ("trabalho_renda", "saude_trabalhador"),
    "inep_taxas_rendimento": ("educacao",),
    "inep_distorcao_idade_serie": ("educacao",),
    "inep_adequacao_formacao_docente": ("educacao",),
    "inep_inse": ("educacao", "socioeconomico"),
    "inep_esforco_docente": ("educacao",),
    "inep_regularidade_docente": ("educacao",),
    "inep_complexidade_gestao": ("educacao",),
    "inep_alunos_por_turma": ("educacao",),
    "inep_horas_aula": ("educacao",),
    "inep_docentes_curso_superior": ("educacao",),
    "inep_censo_escolar_matricula": ("educacao", "socioeconomico"),
    "inep_censo_escolar_docente": ("educacao", "socioeconomico"),
    "inep_censo_escolar_turma": ("educacao", "socioeconomico"),
    "inep_censo_escolar_gestor": ("educacao", "socioeconomico"),
    "inep_censo_escolar_curso_tecnico": ("educacao", "socioeconomico"),
    "inep_ideb_escolas": ("educacao",),
    "inep_ideb_brasil_ufs": ("educacao",),
    "siconfi_dca_anexos": ("economia_saude", "gestao"),
    "siconfi_rreo_anexos": ("economia_saude", "gestao"),
    "seade_obitos_sp_serie": ("mortalidade",),
    "seade_obitos_sp_ano_corrente": ("mortalidade",),
    "seade_nascidos_vivos_sp_serie": ("natalidade", "materno_infantil"),
    "seade_nascidos_vivos_sp_ano_corrente": ("natalidade", "materno_infantil"),
    "seade_mortalidade_geral_sp": ("mortalidade",),
    "seade_mortalidade_infantil_sp": ("mortalidade", "materno_infantil"),
    "seade_esperanca_vida_sp": ("mortalidade", "socioeconomico"),
    "seade_fecundidade_sp": ("natalidade", "materno_infantil"),
    "seade_saude_painel_sp": ("estabelecimentos", "forca_trabalho", "assistencia_hospitalar"),
    "seade_ipvs_2022": ("socioeconomico",),
    "seade_ipvs_2010": ("socioeconomico",),
    "ses_go_mapa_leitos": ("assistencia_hospitalar",),
    "ses_go_dengue": ("vigilancia_epidemiologica",),
    "ses_go_zika_chikungunya": ("vigilancia_epidemiologica",),
    "ses_go_arboviroses_internacao": ("vigilancia_epidemiologica", "assistencia_hospitalar"),
    "ses_go_srag": ("vigilancia_epidemiologica",),
    "ses_go_sindrome_gripal": ("vigilancia_epidemiologica",),
    "ses_go_mortalidade": ("mortalidade", "materno_infantil"),
    "ses_go_hiv_aids": ("vigilancia_epidemiologica",),
    "ses_go_sifilis": ("vigilancia_epidemiologica", "materno_infantil"),
    "ses_go_hepatites": ("vigilancia_epidemiologica",),
    "ses_go_tuberculose": ("vigilancia_epidemiologica",),
    "ses_go_hanseniase": ("vigilancia_epidemiologica",),
    "ses_go_regulacao_indicadores": ("assistencia_ambulatorial", "gestao"),
    "ses_go_oncologia": ("oncologia",),
    "iarc_ci5_xii": ("oncologia",),
    "iarc_monografias_classificacoes": ("oncologia",),
    "sb_brasil_1986": ("atencao_primaria",),
    "sb_brasil_1996": ("atencao_primaria",),
    "sb_brasil_2003": ("atencao_primaria",),
    "pnds_2006": ("materno_infantil", "nutricao"),
    "covitel_2022": ("vigilancia_epidemiologica",),
    "covitel_2023": ("vigilancia_epidemiologica",),
    "cetic_tic_saude_estabelecimentos": ("estabelecimentos",),
    "cetic_tic_domicilios": ("socioeconomico",),
    # Leva 8 (registro em dezembro/2026).
    "ine_cv_indicadores": ("internacional", "socioeconomico"),
    "oms_gho": ("internacional", "mortalidade", "materno_infantil", "imunizacao"),
    "banco_mundial_wdi": ("internacional", "socioeconomico"),
    "onu_ods": ("internacional", "mortalidade", "materno_infantil", "imunizacao"),
    "era5_ponto": ("ambiente_clima",),
    "chirps_v3_diario": ("ambiente_clima",),
    "chirps_v3_mensal": ("ambiente_clima",),
    "openaq_arquivo": ("qualidade_ar",),
}


# --- Regras por prefixo -----------------------------------------------------
#
# Avaliadas em ordem; a primeira que casar vence. Prefixos mais específicos
# vêm antes dos mais genéricos (``cnes_tipounidades`` antes de ``cnes_``).

_PREFIX_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("sisagua_", ("saneamento",)),
    ("saude_indigena_", ("saude_indigena",)),
    ("atencao_primaria_", ("atencao_primaria",)),
    ("ciencia_tecnologia_", ("gestao",)),
    ("ouvidoria_", ("gestao",)),
    ("educacao_saude_", ("forca_trabalho",)),
    ("economia_da_saude_", ("economia_saude",)),
    ("assistencia_a_saude_", ("assistencia_hospitalar", "estabelecimentos")),
    ("cnes_", ("estabelecimentos",)),
    ("arboviroses_", ("vigilancia_epidemiologica",)),
)

# Fonte sem tema aparece como "sem classificação" em vez de sumir da navegação.
_FALLBACK: Tuple[str, ...] = ()


def themes_for(source: str) -> Tuple[str, ...]:
    """Temas de ``source``, na ordem declarada.

    O mapa explícito tem precedência sobre as regras de prefixo. Fonte
    desconhecida devolve tupla vazia em vez de levantar exceção: o catálogo
    cresce sozinho pelo Swagger DEMAS e uma fonte nova não pode quebrar a
    listagem só por ainda não ter sido classificada.
    """
    key = source.strip().lower()
    explicit = _EXPLICIT.get(key)
    if explicit is not None:
        return explicit
    for prefix, themes in _PREFIX_RULES:
        if key.startswith(prefix):
            return themes
    return _FALLBACK


def sources_by_theme(theme: str, sources: Iterable[str]) -> List[str]:
    """Nomes de ``sources`` classificados sob ``theme``, preservando a ordem."""
    slug = theme.strip().lower()
    if slug not in THEMES:
        known = ", ".join(THEMES)
        raise ValueError(f"Unknown theme '{theme}'. Known: {known}")
    return [name for name in sources if slug in themes_for(name)]


def unknown_theme_slugs() -> Tuple[str, ...]:
    """Slugs citados nos mapas que não existem em :data:`THEMES`.

    Existe para o teste de integridade: um erro de digitação num slug criaria
    um tema fantasma, invisível na navegação e silencioso em produção.
    """
    cited = {slug for slugs in _EXPLICIT.values() for slug in slugs}
    cited.update(slug for _, slugs in _PREFIX_RULES for slug in slugs)
    return tuple(sorted(cited - set(THEMES)))
