"""Gera site/assets/catalog-data.js — catálogo detalhado das fontes do Guaraci.

Fontes de verdade:
- DownloadService: parâmetros (tipo, default, allowed_values, min/max, fase) e modo.
- guaraci/data/field_dictionary.json: campos reais amostrados por fonte.
- guaraci.orchestrator.cadence.profile_for: cadência e piso histórico.
- CURATED (abaixo): nome de exibição, descrição PT, grupo, mantenedor e área
  (conteúdo editorial herdado do antigo site/assets/bases.js).
- reports/discover_stats.json (opcional, gerado por --live): contagem de
  arquivos ao vivo no FTP do DATASUS.

Uso:
    python scripts/build_site_catalog.py            # gera o catálogo
    python scripts/build_site_catalog.py --live     # + discover ao vivo (FTP)
    python scripts/build_site_catalog.py --refresh  # ignora o cache e reconsulta o FTP
    python scripts/build_site_catalog.py --refresh=resp,sih   # só essas fontes
"""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    # Permite `python scripts/build_site_catalog.py` sem instalação editável,
    # como já faz scripts/sample_sources.py; sem isso o script morre num
    # ModuleNotFoundError na importação de `guaraci`, lá pela linha 260.
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "site" / "assets" / "catalog-data.js"
DICT = ROOT / "guaraci" / "data" / "field_dictionary.json"
STATS = ROOT / "reports" / "discover_stats.json"
VOLUME = ROOT / "guaraci" / "data" / "volume_estimates.json"

# ─── Conteúdo editorial (área: saude | pop | clima | san) ───
MS = "Ministério da Saúde"
SVS = "Ministério da Saúde — Secretaria de Vigilância em Saúde"
PNI_M = "Ministério da Saúde — Programa Nacional de Imunizações"
AMB = "Ministério da Saúde — Vigilância em Saúde Ambiental"
SESAI = "Ministério da Saúde — SESAI"
APS = "Ministério da Saúde — Atenção Primária à Saúde"
DGITS = "Ministério da Saúde — DGITS"
DTS = "Ministério da Saúde (DATASUS)"
CONEP = "Ministério da Saúde, CONEP"
ANV = "ANVISA, Agência Nacional de Vigilância Sanitária"

G_FTP = "DATASUS · sistemas nacionais"
G_VIG = "Emergências e vigilância"
G_ARBO = "Arboviroses · catálogo aberto"
G_VMA = "Vigilância e meio ambiente"
G_VAC = "Vacinação"
G_CNES = "CNES · catálogo aberto"
G_SIS = "Sisagua · qualidade da água"
G_IND = "Saúde indígena · SASISUS/SIASI"
G_AP = "Atenção primária"
G_AS = "Assistência à saúde"
G_ECO = "Economia da saúde"
G_CT = "Ciência e tecnologia · DGITS"
G_PB = "Plataforma Brasil"
G_OUT = "Outras áreas do catálogo aberto"
G_IBGE = "IBGE · população e economia"
G_NASA = "NASA · clima e ambiente"
G_SAN = "Saneamento · gov.br"
G_AMB = "Ambiental · clima, água e território"
G_ANV = "ANVISA · vigilância sanitária"
G_INQ = "Inquéritos populacionais · microdados"
G_EDU = "Educação · INEP"
G_TRA = "Trânsito · PRF"
G_ONC = "Câncer · INCA"
G_MDS = "Assistência social · MDS"
G_AGR = "Agropecuária · IBGE"
G_TRB = "Trabalho e emprego · MTE"
G_SEG = "Segurança pública e direitos humanos"
G_INV = "Investimento público e séries econômicas"
G_EST = "Frente estadual · SP e RJ"
G_TER = "Território e fiscalização ambiental"
G_PREV = "Previdência social · INSS"
G_TRN = "Trânsito · Senatran"
G_ECOA = "Atividade econômica · CNPJ e BNDES"
G_AGM = "Agropecuária · MAPA e crédito rural"
G_EST2 = "Frente municipal e estadual · PE, RS e MG"
IBAMA = "IBAMA, Instituto Brasileiro do Meio Ambiente e dos Recursos Naturais Renováveis"
MTE = "MTE, Ministério do Trabalho e Emprego"
INSS = "INSS, Instituto Nacional do Seguro Social"
SENATRAN = "Senatran, Secretaria Nacional de Trânsito"
RFB = "Receita Federal do Brasil"
BNDES = "BNDES, Banco Nacional de Desenvolvimento Econômico e Social"
MAPA = "MAPA, Ministério da Agricultura e Pecuária"
BCB = "Banco Central do Brasil"
PREF_RECIFE = "Prefeitura do Recife"
PREF_POA = "Prefeitura de Porto Alegre"
FHEMIG = "FHEMIG, Fundação Hospitalar do Estado de Minas Gerais"
SES_MG = "SES-MG, Secretaria de Estado de Saúde de Minas Gerais"
G_REF = "Tabelas de referência · códigos oficiais"
G_GO = "Estados · Goiás"
G_IARC = "Câncer · IARC"
CONCLA = "CONCLA/IBGE, Comissão Nacional de Classificação"
TSE = "TSE, Tribunal Superior Eleitoral"
SEADE = "Fundação SEADE, Governo do Estado de São Paulo"
SES_GO = "SES-GO, Secretaria de Estado da Saúde de Goiás"
IARC = "IARC, Agência Internacional de Pesquisa em Câncer (OMS)"
CETIC = "Cetic.br, NIC.br"
COVITEL = "Projeto Covitel, Vital Strategies, Ministério da Saúde e Ufpel"
INEP = "INEP, Instituto Nacional de Estudos e Pesquisas Educacionais Anísio Teixeira"
# Leva 8 (registro em dezembro/2026)
G_INT = "Comparação internacional · Brasil e Cabo Verde"
G_GRD = "Clima em grade e qualidade do ar"
INE_CV = "INE Cabo Verde, Instituto Nacional de Estatística"
OMS = "OMS, Organização Mundial da Saúde"
BM = "Banco Mundial"
ONU = "ONU, Divisão de Estatística"
ECMWF = "ECMWF e Copernicus, Serviço de Mudanças Climáticas (C3S)"
CHC = "CHC, Climate Hazards Center (UC Santa Barbara)"
OPENAQ = "OpenAQ"

# key → (nome exibição, descrição, grupo, mantenedor, área)
CURATED = {
    # DATASUS FTP (microdados)
    "sih": ("SIH", "Internações hospitalares pelo SUS", G_FTP, DTS, "saude"),
    "sim_obitos_fetais": ("SIM · óbitos fetais", "Declarações de óbito fetal, arquivo nacional por ano desde 1996", G_FTP, DTS, "saude"),
    "sim": ("SIM", "Mortalidade — óbitos e causas", G_FTP, DTS, "saude"),
    "sinan": ("SINAN", "Notificação compulsória de agravos", G_FTP, DTS, "saude"),
    "sinasc": ("SINASC", "Nascidos vivos", G_FTP, DTS, "saude"),
    "sia": ("SIA-SUS", "Atendimentos ambulatoriais (14 subgrupos)", G_FTP, DTS, "saude"),
    "cnes": ("CNES", "Cadastro de estabelecimentos de saúde (13 subgrupos)", G_FTP, DTS, "saude"),
    "pni": ("PNI (histórico)", "Imunizações, base legada", G_FTP, DTS, "saude"),
    "ciha": ("CIHA", "Comunicação de internação hospitalar e ambulatorial", G_FTP, DTS, "saude"),
    "cih": ("CIH (legado 2008–2010)", "Internações, versão anterior ao SIH", G_FTP, DTS, "saude"),
    "siscan": ("SISCAN", "Rastreamento de câncer de colo do útero e mama", G_FTP, DTS, "saude"),
    "sisprenatal": ("SISPRENATAL", "Acompanhamento de pré-natal", G_FTP, DTS, "saude"),
    "resp": ("RESP", "Microcefalia e arboviroses na gestação", G_FTP, DTS, "saude"),
    "pce": ("PCE", "Controle da esquistossomose", G_FTP, DTS, "saude"),
    "painel_oncologia": ("Painel de Oncologia", "Produção de tratamentos oncológicos", G_FTP, DTS, "saude"),
    # Emergências e vigilância (vitrine OpenDataSUS)
    "dengue": ("Dengue", "Casos notificados de dengue", G_VIG, SVS, "saude"),
    "chikungunya": ("Chikungunya", "Casos notificados de chikungunya", G_VIG, SVS, "saude"),
    "zikavirus": ("Zika", "Casos notificados de zika vírus", G_VIG, SVS, "saude"),
    "febre_amarela": ("Febre amarela", "Casos notificados de febre amarela", G_VIG, SVS, "saude"),
    "mpox": ("Mpox", "Casos notificados de mpox", G_VIG, SVS, "saude"),
    "sindrome_gripal_leve": ("Síndrome gripal leve", "Notificações de síndrome gripal leve", G_VIG, SVS, "saude"),
    "srag_demas": ("SRAG", "Síndrome respiratória aguda grave", G_VIG, SVS, "saude"),
    "srag_arquivos": ("SRAG — bancos anuais", "Bancos anuais consolidados (2019–2026), arquivo bruto do portal", G_VIG, SVS, "saude"),
    "srag_arquivos_2009_2012": ("SRAG: banco histórico 2009-2012", "Gripe influenza no layout antigo do SINAN, com a pandemia de H1N1 de 2009", G_VIG, SVS, "saude"),
    "srag_arquivos_2013_2018": ("SRAG: banco histórico 2013-2018", "Gripe influenza no layout antigo do SINAN, anterior ao SIVEP-Gripe atual", G_VIG, SVS, "saude"),
    "esavi": ("ESAVI", "Eventos adversos pós-vacinação", G_VIG, SVS, "saude"),
    "doses_aplicadas_pni": ("Doses aplicadas (PNI)", "Painel de vacinação — doses aplicadas", G_VIG, PNI_M, "saude"),
    # Arboviroses · catálogo aberto
    # (pre-Fase-A cleanup: "arboviroses_chikungunya"/"arboviroses_dengue"/
    # "arboviroses_febre_amarela_humanos_primatas_nao_humanos" no longer exist
    # as registered sources — superseded by the manual "chikungunya"/"dengue"/
    # "febre_amarela" entries under "Emergências e vigilância" above; removed
    # here since they were blocking `python scripts/build_site_catalog.py`
    # with an unrelated pre-existing "entradas CURATED sem fonte" error.)
    # Vigilância e meio ambiente
    # ("vigilancia_e_meio_ambiente_mpox" removed for the same reason — see note above.)
    "vigilancia_e_meio_ambiente_sistema_de_informacao_sobre_mortalidade": ("Mortalidade (catálogo aberto)", "Sistema de informação sobre mortalidade via catálogo aberto", G_VMA, SVS, "saude"),
    "vigilancia_e_meio_ambiente_sistema_de_informacao_sobre_nascidos_vivos": ("Nascidos vivos (catálogo aberto)", "Sistema de informação sobre nascidos vivos via catálogo aberto", G_VMA, SVS, "saude"),
    # Vacinação
    # ("vacinacao_esavi" removed for the same reason — see note above.)
    "vacinacao_sistema_de_informacao_de_insumos_estrategicos": ("Insumos estratégicos de vacinação", "Estoque e distribuição de insumos", G_VAC, PNI_M, "saude"),
    # CNES · catálogo aberto
    "arboviroses_febre_amarela_epzootias": ("Febre amarela, epizootias", "Eventos em primatas não humanos por macrorregião, UF e mês", G_ARBO, SVS, "saude"),
    "cnes_estabelecimentos": ("Estabelecimentos de saúde", "Cadastro nacional via catálogo aberto", G_CNES, "Ministério da Saúde (CNES)", "saude"),
    "cnes_estabelecimentos_por_codigo_cnes": ("Estabelecimentos por código CNES", "Consulta individual por código", G_CNES, "Ministério da Saúde (CNES)", "saude"),
    "cnes_tipounidades": ("Tipos de unidade de saúde", "Tabela de tipos de unidade", G_CNES, "Ministério da Saúde (CNES)", "saude"),
    "cnes_tipounidades_por_codigo_tipo_unidade": ("Tipos de unidade por código", "Consulta individual por código", G_CNES, "Ministério da Saúde (CNES)", "saude"),
    # Sisagua
    "sisagua_vigilancia_parametros_basicos": ("Vigilância — parâmetros básicos", "Qualidade da água para consumo humano", G_SIS, AMB, "saude"),
    "sisagua_controle_semestral": ("Controle semestral", "Monitoramento semestral da água", G_SIS, AMB, "saude"),
    "sisagua_controle_mensal_parametros_basicos": ("Controle mensal — parâmetros básicos", "Monitoramento mensal da água", G_SIS, AMB, "saude"),
    "sisagua_pontos_de_captacao": ("Pontos de captação de água", "Localização dos pontos de captação", G_SIS, AMB, "saude"),
    "sisagua_cadastro_carro_pipa_populacao": ("Carros-pipa — população atendida", "Abastecimento emergencial por carros-pipa", G_SIS, AMB, "saude"),
    "sisagua_cadastro_carro_pipa_procedencia": ("Carros-pipa — procedência da água", "Origem da água distribuída", G_SIS, AMB, "saude"),
    "sisagua_controle_mensal_amostras_fora_do_padrao": ("Controle mensal — amostras fora do padrão", "Amostras em desacordo com o padrão", G_SIS, AMB, "saude"),
    "sisagua_controle_mensal_demais_parametros": ("Controle mensal — demais parâmetros", "Parâmetros complementares mensais", G_SIS, AMB, "saude"),
    "sisagua_controle_mensal_infraestrutura_operacional": ("Controle mensal — infraestrutura operacional", "Infraestrutura dos sistemas de abastecimento", G_SIS, AMB, "saude"),
    "sisagua_controle_mensal_plano_amostragem": ("Controle mensal — plano de amostragem", "Planos de amostragem dos sistemas", G_SIS, AMB, "saude"),
    "sisagua_populacao_abastecida": ("População abastecida", "População atendida por sistema", G_SIS, AMB, "saude"),
    "sisagua_tratamento_de_agua": ("Tratamento de água", "Formas de tratamento aplicadas", G_SIS, AMB, "saude"),
    "sisagua_tratamento_agua": ("Tratamento de água — cadastro", "Cadastro de tratamento de água, arquivo bruto do portal", G_SIS, AMB, "saude"),
    "sisagua_vigilancia_cianobacterias_e_cianotoxinas": ("Vigilância — cianobactérias e cianotoxinas", "Monitoramento de cianobactérias", G_SIS, AMB, "saude"),
    "sisagua_vigilancia_demais_parametros": ("Vigilância — demais parâmetros", "Parâmetros complementares de vigilância", G_SIS, AMB, "saude"),
    # Saúde indígena
    "anvisa_vigimed_notificacoes": ("VigiMed: notificações", "Farmacovigilância: eventos adversos a medicamentos e vacinas notificados à ANVISA", G_ANV, ANV, "saude"),
    "anvisa_vigimed_medicamentos": ("VigiMed: medicamentos", "Medicamentos citados em cada notificação, com princípio ativo e código ATC", G_ANV, ANV, "saude"),
    "anvisa_vigimed_reacoes": ("VigiMed: reações", "Reações de cada notificação em MedDRA, com gravidade e desfecho", G_ANV, ANV, "saude"),
    "anvisa_tecnovigilancia": ("Tecnovigilância", "Queixas técnicas e eventos adversos com dispositivos médicos, desde 2012", G_ANV, ANV, "saude"),
    "anvisa_hemovigilancia": ("Hemovigilância", "Reações transfusionais e eventos do ciclo do sangue, desde 2006", G_ANV, ANV, "saude"),
    "anvisa_medicamentos_registrados": ("Medicamentos registrados", "Registro, categoria regulatória, classe terapêutica e situação de cada medicamento", G_ANV, ANV, "saude"),
    "anvisa_cmed_precos": ("CMED: preços de medicamentos", "Preço fábrica e preço máximo ao consumidor por apresentação e alíquota de ICMS", G_ANV, ANV, "saude"),
    "anvisa_cmed_precos_governo": ("CMED: preços para compras públicas", "Preço máximo de venda ao governo (PMVG) por apresentação", G_ANV, ANV, "saude"),
    "sesai_tuberculose": ("Tuberculose na saúde indígena", "Casos de tuberculose atendidos pelo SIASI, com paciente desidentificado", G_IND, SESAI, "saude"),
    "enani_2019": ("ENANI-2019", "Inquérito nacional de alimentação e nutrição infantil, microdados com 26 bancos imputados", G_OUT, MS, "saude"),
    "saude_indigena_sesai_atendimentos": ("Atendimentos da SESAI", "Atendimentos em territórios indígenas por UF e mês", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_recursos_humanos": ("Recursos humanos da SESAI", "Profissionais lotados nos distritos sanitários", G_IND, SESAI, "saude"),
    "saude_indigena_sasisus_esgotamento_sanitario": ("Esgotamento sanitário em aldeias", "Saneamento em territórios indígenas", G_IND, SESAI, "saude"),
    "saude_indigena_sasi_sus_gerenciamento_de_residuos_solidos": ("Gerenciamento de resíduos sólidos", "Resíduos sólidos em aldeias", G_IND, SESAI, "saude"),
    "saude_indigena_acompanhamento_obra_infraestrutura_saude": ("Obras de infraestrutura de saúde", "Acompanhamento de obras em territórios indígenas", G_IND, SESAI, "saude"),
    "saude_indigena_planilha_de_fornecimento_e_monitoramento_da_qualidade_da_agua_acesso_a_agua": ("Fornecimento e qualidade da água", "Acesso à água em aldeias", G_IND, SESAI, "saude"),
    "saude_indigena_planilha_registros_habilitacao_recebimento_incentivo": ("Habilitação e recebimento de incentivo", "Registros de habilitação e incentivos", G_IND, SESAI, "saude"),
    "saude_indigena_sistema_de_atencao_a_saude_indigena_modulo_de_vigilancia_alimentar_e_nutricional": ("Vigilância alimentar e nutricional indígena", "Estado nutricional de povos indígenas", G_IND, SESAI, "saude"),
    "saude_indigena_siasi_acompanhamento_gestacional": ("Acompanhamento gestacional (SIASI)", "Gestação em povos indígenas", G_IND, SESAI, "saude"),
    "saude_indigena_siasi_modulo_morbidades": ("Módulo de morbidades (SIASI)", "Morbidades em povos indígenas", G_IND, SESAI, "saude"),
    "saude_indigena_siasi_modulo_saude_bucal_ficha3": ("Saúde bucal — ficha 3", "Atividades coletivas: escovação supervisionada, flúor gel, educação em saúde", G_IND, SESAI, "saude"),
    "saude_indigena_siasi_modulo_saude_bucal_ficha4": ("Saúde bucal — ficha 4", "Ficha odontológica individual: prótese, fluorose, má-formação orofacial", G_IND, SESAI, "saude"),
    "saude_indigena_siasi_modulo_saude_bucal_ficha7": ("Saúde bucal — ficha 7", "Procedimentos clínicos das equipes multidisciplinares (EMSI)", G_IND, SESAI, "saude"),
    "saude_indigena_indicadores_enfrentamento_monitoramento_covid19_indigenas": ("Covid-19 em povos indígenas", "Enfrentamento e monitoramento da Covid-19", G_IND, SESAI, "saude"),
    # Atenção primária
    "atencao_primaria_pmmb_consolidado": ("PMMB, consolidado", "Dados gerais do Programa Médicos pelo Brasil", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_relacao_nominal_ativo": ("PMMB, relação nominal de ativos", "Profissionais em atividade, um por linha", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_serie_historica": ("PMMB — série histórica", "Evolução histórica do programa", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_relacao_nominal_coparticipacao": ("PMMB, coparticipação", "Vínculos por município e início de atividades", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_relatorio_historico_cadastro_cnes": ("PMMB, histórico de cadastro no CNES", "Vínculos do programa no cadastro de estabelecimentos", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_especialista_consolidado": ("PMMB Especialista, consolidado", "Dados gerais do módulo de especialistas", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_especialista_relacao_nominal_ativo": ("PMMB Especialista, relação nominal de ativos", "Especialistas em atividade, um por linha", G_AP, APS, "saude"),
    "atencao_primaria_pmmb_especialista_serie_historica": ("PMMB Especialista, série histórica", "Evolução do módulo de especialistas", G_AP, APS, "saude"),
    "atencao_primaria_cadastro_vinculado_programa_previne_brasil": ("Cadastro vinculado ao Previne Brasil", "Cadastros do programa Previne Brasil", G_AP, APS, "saude"),
    "atencao_primaria_indicador_desempenho_programa_previne_brasil": ("Indicador de desempenho do Previne Brasil", "Indicadores de desempenho", G_AP, APS, "saude"),
    # Assistência à saúde
    "assistencia_a_saude_hospitais_e_leitos": ("Hospitais e leitos", "Capacidade hospitalar instalada", G_AS, MS, "saude"),
    "assistencia_a_saude_registro_de_ocupacao_hospitalar_covid_19": ("Ocupação hospitalar — Covid-19", "Ocupação de leitos na pandemia", G_AS, MS, "saude"),
    "assistencia_a_saude_unidade_basicas_de_saude": ("Unidades básicas de saúde", "Rede de UBS do país", G_AS, MS, "saude"),
    # Economia da saúde
    "economia_da_saude_bps": ("BPS", "Indicadores de economia da saúde", G_ECO, MS, "saude"),
    "economia_da_saude_sistema_de_apuracao_e_gestao_de_custos_do_sus_apurasus": ("ApuraSUS", "Apuração e gestão de custos do SUS", G_ECO, MS, "saude"),
    # Ciência e tecnologia
    "ciencia_tecnologia_dgits_contribuicoes_consultas_publicas": ("Contribuições em consultas públicas", "Participação social em consultas", G_CT, DGITS, "saude"),
    "ciencia_tecnologia_dgits_controle_demandas_conitec": ("Controle de demandas da CONITEC", "Demandas de incorporação de tecnologias", G_CT, DGITS, "saude"),
    "ciencia_tecnologia_dgits_controle_pcdt": ("Controle de PCDT", "Protocolos e diretrizes terapêuticas", G_CT, DGITS, "saude"),
    "ciencia_tecnologia_dgits_tecnologias_diretrizes": ("Tecnologias e diretrizes", "Tecnologias avaliadas e diretrizes", G_CT, DGITS, "saude"),
    # Plataforma Brasil (a origem moveu os dois endpoints para /ciencia-tecnologia
    # e o grupo /plataformabr deixou de existir; verificado em 2026-09-03, os
    # sucessores respondem 200 mas ainda não publicam linha alguma)
    "ciencia_tecnologia_plataformabr_pesquisa_saude": ("Plataforma Brasil, pesquisas em saúde", "Pesquisas com seres humanos registradas", G_PB, CONEP, "saude"),
    "ciencia_tecnologia_plataformabr_projeto_aprovado": ("Plataforma Brasil, projetos aprovados", "Projetos com parecer favorável do sistema CEP/CONEP", G_PB, CONEP, "saude"),
    # Ouvidoria (verificado em 2026-09-03: a origem responde 500 nos dois)
    "ouvidoria_ouvidor2": ("Ouvidoria, manifestações (Ouvidor 2)", "Manifestações por UF, esfera e status", G_OUT, MS, "saude"),
    "ouvidoria_ouvidor3": ("Ouvidoria, manifestações (Ouvidor 3)", "Manifestações por canal de entrada, UF e status", G_OUT, MS, "saude"),
    # Outras áreas
    "sisvan_estado_nutricional_arquivos": ("Sisvan · arquivos anuais", "Acompanhamentos do estado nutricional, um arquivo por ano de 2008 a 2023", G_OUT, MS, "saude"),
    "pni_doses_aplicadas_arquivos": ("Doses aplicadas (PNI) · arquivos mensais", "Microdados das doses aplicadas, um arquivo por mês desde 2020", G_VAC, PNI_M, "saude"),
    "sisvan_estado_nutricional": ("Sisvan", "Estado nutricional da população", G_OUT, MS, "saude"),
    "daf_estoque_medicamentos_bnafar_horus": ("DAF", "Estoque de medicamentos (BNAFAR/Hórus)", G_OUT, MS, "saude"),
    "educacao_em_saude_pvc": ("Educação em saúde (PVC)", "Ações de educação em saúde", G_OUT, MS, "saude"),
    "macrorregiao_e_regiao_de_saude_municipio": ("Macrorregião e região de saúde", "Regiões de saúde por município", G_OUT, MS, "saude"),
    "outros_temas_ced": ("Outros temas (CED)", "Temas complementares do catálogo", G_OUT, MS, "saude"),
    "prevencao_e_promocao_distribuicao_epi_insumo": ("Distribuição de insumos (EPI)", "Prevenção e promoção — insumos", G_OUT, MS, "saude"),
    # IBGE
    "ibge_populacao": ("População estimada", "Estimativas anuais de população", G_IBGE, "IBGE", "pop"),
    "ibge_populacao_idade_sexo": ("População por idade e sexo (Censo)", "Pirâmide etária do Censo", G_IBGE, "IBGE", "pop"),
    "ibge_pib_municipios": ("PIB dos municípios", "Produto interno bruto municipal", G_IBGE, "IBGE", "pop"),
    "ibge_nascidos_vivos_rc": ("Nascidos vivos (registro civil)", "Nascimentos por mês/sexo — registro cartorial", G_IBGE, "IBGE", "pop"),
    "ibge_obitos_rc": ("Óbitos (registro civil)", "Óbitos por mês/sexo — registro cartorial", G_IBGE, "IBGE", "pop"),
    "ibge_area_territorial": ("Área territorial e densidade", "Área, população e densidade demográfica (Censo 2022)", G_IBGE, "IBGE", "pop"),
    "ibge_casamentos": ("Casamentos (registro civil)", "Casamentos por mês do registro — registro cartorial", G_IBGE, "IBGE", "pop"),
    "ibge_divorcios": ("Divórcios (registro civil)", "Divórcios concedidos em 1ª instância — registro cartorial", G_IBGE, "IBGE", "pop"),
    "ibge_saneamento_agua": ("Saneamento: abastecimento de água (Censo)", "Domicílios por forma de abastecimento de água (Censo 2022)", G_IBGE, "IBGE", "san"),
    "ibge_saneamento_esgoto": ("Saneamento: esgotamento sanitário (Censo)", "Domicílios por tipo de esgotamento sanitário (Censo 2022)", G_IBGE, "IBGE", "san"),
    "ibge_saneamento_lixo": ("Saneamento: destino do lixo (Censo)", "Domicílios por destino do lixo (Censo 2022)", G_IBGE, "IBGE", "san"),
    # NASA
    "nasa_power": ("POWER", "Temperatura, radiação solar e vento", G_NASA, "NASA (EUA)", "clima"),
    "nasa_gpm": ("GPM IMERG", "Precipitação estimada por satélite", G_NASA, "NASA (EUA)", "clima"),
    "nasa_firms": ("FIRMS", "Focos de incêndio detectados por satélite", G_NASA, "NASA (EUA)", "clima"),
    # Ambiental (fontes brasileiras primárias)
    "inmet_estacoes": ("Estações Automáticas (INMET)", "Séries horárias históricas das estações meteorológicas automáticas", G_AMB, "INMET", "clima"),
    # Ambiental (Brasil)
    "inpe_queimadas": ("Queimadas (BDQueimadas)", "Focos de incêndio do programa nacional do INPE", G_AMB, "INPE", "clima"),
    # Saneamento
    "snis": ("SNIS", "Sistema Nacional de Informações sobre Saneamento", G_SAN, "Governo federal — gov.br (SNIS/SINISA)", "san"),
    "sinisa": ("SINISA", "Sistema Nacional de Informações em Saneamento Básico", G_SAN, "Governo federal — gov.br (SNIS/SINISA)", "san"),
    # Ambiental (INPE/INMET/ANA)
    "ana_hidro": ("ANA HidroWebService", "Séries telemétricas de chuva, nível e vazão por estação", G_AMB, "ANA — Agência Nacional de Águas", "clima"),
    # Qualidade do ar (CETESB/SP). A descrição diz "índice" e não "concentração"
    # de propósito: é o que a fonte entrega, e confundir os dois inviabiliza
    # qualquer uso dose-resposta.
    "cetesb_qualar": ("CETESB QUALAR", "Índice horário de qualidade do ar por estação, últimas 48 horas (não é concentração)", G_AMB, "CETESB — Companhia Ambiental do Estado de São Paulo", "clima"),
    "cetesb_estacoes": ("CETESB · estações de monitoramento", "Cadastro geolocalizado das estações de qualidade do ar, com município e índice corrente", G_AMB, "CETESB — Companhia Ambiental do Estado de São Paulo", "clima"),
    "cetesb_qualar_horario": ("CETESB QUALAR · concentração horária", "Concentração medida de poluentes e variáveis meteorológicas por estação, série histórica (exige conta no QUALAR)", G_AMB, "CETESB — Companhia Ambiental do Estado de São Paulo", "clima"),
    # Leva de outubro/2026
    "mma_monitorar": ("MonitorAr", "Concentração horária de poluentes e meteorologia das redes estaduais de qualidade do ar, desde 2022", G_AMB, "MMA, Ministério do Meio Ambiente e Mudança do Clima", "clima"),
    "atencao_primaria_siaps_atendimento_individual": ("SIAPS · atendimento individual", "Atendimentos da atenção primária por município, CID/CIAP2, sexo, raça/cor e equipe, por competência", G_AP, APS, "saude"),
    "atencao_primaria_siaps_cadastro_individual": ("SIAPS · cadastro individual", "Pessoas cadastradas na atenção primária por município e perfil, por competência", G_AP, APS, "saude"),
    "vigitel": ("Vigitel", "Inquérito telefônico de fatores de risco para doenças crônicas nas capitais, microdados com peso, 2006 a 2024", G_INQ, SVS, "saude"),
    "ibama_agrotoxicos_comercializacao": ("Comercialização de agrotóxicos", "Vendas por ingrediente ativo, classe de uso e UF, por semestre", G_AMB, "IBAMA, Instituto Brasileiro do Meio Ambiente e dos Recursos Naturais Renováveis", "clima"),
    "farmacia_popular_indicadores": ("Farmácia Popular · indicadores", "Pessoas atendidas pelo programa por município e modalidade, 14 indicadores", G_ECO, MS, "saude"),
    "fns_repasses_fundo_a_fundo": ("Repasses fundo a fundo (FNS)", "Transferências federais do SUS por ente, bloco e estratégia, desde 2002", G_ECO, "Ministério da Saúde, Fundo Nacional de Saúde", "saude"),
    "siconfi_dca_despesa_funcao": ("SICONFI · despesa em saúde", "Despesa por função Saúde e subfunções declarada por estados e municípios, desde 2014", G_ECO, "Tesouro Nacional", "saude"),
    "ibge_pns": ("PNS", "Pesquisa Nacional de Saúde, microdados de 2013 e 2019", G_INQ, "IBGE", "saude"),
    "ibge_pense": ("PeNSE", "Pesquisa Nacional de Saúde do Escolar, microdados de 2012 a 2024", G_INQ, "IBGE", "saude"),
    "ibge_pof": ("POF 2017-2018", "Pesquisa de Orçamentos Familiares, microdados com consumo alimentar e despesas", G_INQ, "IBGE", "pop"),
    "inpe_deter_amazonia": ("DETER Amazônia", "Alertas de desmatamento e degradação na Amazônia Legal, com município e área, desde 2016", G_AMB, "INPE", "clima"),
    "inpe_deter_cerrado": ("DETER Cerrado", "Alertas de desmatamento no Cerrado, com município e área, desde 2018", G_AMB, "INPE", "clima"),
    "inpe_prodes": ("PRODES", "Desmatamento anual mapeado por bioma, com UF, classe e área", G_AMB, "INPE", "clima"),
    # Leva 2 de outubro/2026
    "ibge_censo_cor_raca_idade_sexo": ("Censo: cor ou raça, sexo e idade", "População por cor ou raça, sexo e grupo de idade até o município, 2010 e 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_alfabetizacao": ("Censo: alfabetização", "Pessoas de 15 anos ou mais alfabetizadas, por sexo, cor ou raça e idade, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_indigena": ("Censo: população indígena", "População indígena por sexo, idade, quesito de declaração e localização do domicílio, 2010 e 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_quilombola": ("Censo: população quilombola", "População quilombola por sexo, idade e localização do domicílio, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_adensamento": ("Censo: adensamento domiciliar", "Domicílios por número de moradores por dormitório, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_paredes": ("Censo: material das paredes", "Domicílios por material das paredes externas, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_deficiencia": ("Censo: pessoas com deficiência", "Pessoas com deficiência por sexo, idade e cor ou raça, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_pnadc_visita1": ("PNAD Contínua · visita 1", "Microdados anuais de domicílios e moradores, 2012 a 2025, com pesos replicados", G_INQ, "IBGE", "pop"),
    "ibge_pnadc_visita5": ("PNAD Contínua · visita 5", "Microdados anuais com o rendimento de todas as fontes, cuidados e afazeres domésticos, 2016 a 2024", G_INQ, "IBGE", "pop"),
    "ibge_pnadc_trimestre1": ("PNAD Contínua · 1º trimestre", "Módulo de saúde de 2023: vacinação contra a covid-19 e sequelas da doença", G_INQ, "IBGE", "pop"),
    "ibge_pnadc_trimestre2": ("PNAD Contínua · 2º trimestre", "Módulos de educação e de cuidados de crianças, 2016 a 2025", G_INQ, "IBGE", "pop"),
    "ibge_pnadc_trimestre3": ("PNAD Contínua · 3º trimestre", "Módulos de turismo e de trabalho por plataformas digitais, 2019 a 2025", G_INQ, "IBGE", "pop"),
    "ibge_pnadc_trimestre4": ("PNAD Contínua · 4º trimestre", "Módulos de TIC, segurança alimentar, vitimização e outras formas de trabalho, 2016 a 2025", G_INQ, "IBGE", "pop"),
    "inep_censo_escolar": ("Censo Escolar · escolas", "Infraestrutura das escolas (água, esgoto, alimentação, internet), por ano desde 2007", G_EDU, "INEP, Instituto Nacional de Estudos e Pesquisas Educacionais Anísio Teixeira", "pop"),
    "prf_acidentes_ocorrencias": ("Acidentes em rodovias federais · ocorrências", "Acidentes registrados pela PRF com causa, tipo, vítimas e localização, desde 2007", G_TRA, "PRF, Polícia Rodoviária Federal", "saude"),
    "inca_rhc": ("Registros Hospitalares de Câncer", "Casos de câncer atendidos nos hospitais com RHC, com topografia, morfologia, estadiamento e tratamento, desde 1985", G_ONC, "INCA, Instituto Nacional de Câncer", "saude"),
    "prf_acidentes_pessoas": ("Acidentes em rodovias federais · pessoas", "Envolvidos nos acidentes com idade, sexo, tipo de veículo e estado físico, desde 2007", G_TRA, "PRF, Polícia Rodoviária Federal", "saude"),
    "siops_indicadores_municipios": ("SIOPS · indicadores municipais", "Indicadores de receita e despesa em saúde dos municípios, incluindo a aplicação mínima da EC 29, desde 2000", G_ECO, MS, "saude"),
    "siops_indicadores_estados": ("SIOPS · indicadores estaduais", "Indicadores de receita e despesa em saúde dos estados, desde 2002", G_ECO, MS, "saude"),
    "siconfi_rreo_saude": ("SICONFI · RREO saúde", "Despesa bimestral na função Saúde declarada por estados e municípios, desde 2015", G_ECO, "Tesouro Nacional", "saude"),
    "mgdi_samu": ("SAMU 192 · indicadores", "Indicadores municipais do SAMU 192", G_AS, MS, "saude"),
    "mgdi_upa": ("UPA 24h · indicadores", "Indicadores municipais das Unidades de Pronto Atendimento", G_AS, MS, "saude"),
    "mgdi_raps": ("RAPS · indicadores", "Indicadores municipais da Rede de Atenção Psicossocial", G_AS, MS, "saude"),
    "mgdi_emulti": ("eMulti · indicadores", "Indicadores municipais das equipes multiprofissionais da atenção primária", G_AP, APS, "saude"),
    "mgdi_academia_saude": ("Academia da Saúde · indicadores", "Indicadores municipais do programa Academia da Saúde", G_AP, APS, "saude"),
    "mgdi_saude_bucal": ("Saúde bucal · indicadores", "Indicadores municipais da rede de atenção em saúde bucal", G_AP, APS, "saude"),
    "mgdi_telessaude": ("Telessaúde · indicadores", "Indicadores do programa Telessaúde", G_AP, MS, "saude"),
    "atencao_primaria_pmme_instituicoes_formadoras": ("PMME · instituições formadoras", "Instituições e redes formadoras do programa de especialistas", G_AP, APS, "saude"),
    "educacao_saude_pet_saude": ("PET-Saúde", "Projetos e bolsas do Programa de Educação pelo Trabalho para a Saúde", G_OUT, MS, "saude"),
    "educacao_saude_sig_residencia_medica": ("Residência médica", "Programas e bolsas de residência médica por instituição", G_OUT, MS, "saude"),
    "educacao_saude_sig_residencia_area_profissional": ("Residência em área profissional", "Programas e bolsas de residência multiprofissional e em área profissional", G_OUT, MS, "saude"),
    "vigilancia_e_meio_ambiente_svsa_populacao_residente": ("População residente (SVSA)", "População por município, sexo e idade usada nos indicadores do Ministério da Saúde", G_VMA, SVS, "saude"),
    "saude_indigena_sesai_acidentes_ofidicos": ("SESAI · acidentes ofídicos", "Registros da saúde indígena sobre acidentes ofídicos, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_arboviroses": ("SESAI · arboviroses", "Registros da saúde indígena sobre arboviroses, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_assistencia_farmaceutica": ("SESAI · assistência farmacêutica", "Registros da saúde indígena sobre assistência farmacêutica, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_cobertura_vacinal": ("SESAI · cobertura vacinal", "Registros da saúde indígena sobre cobertura vacinal, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_covid19": ("SESAI · Covid-19", "Registros da saúde indígena sobre Covid-19, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_demografico": ("SESAI · cadastro demográfico", "Registros da saúde indígena sobre cadastro demográfico, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_doencas_diarreicas_agudas": ("SESAI · doenças diarreicas agudas", "Registros da saúde indígena sobre doenças diarreicas agudas, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_doencas_imunopreveniveis": ("SESAI · doenças imunopreveníveis", "Registros da saúde indígena sobre doenças imunopreveníveis, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_doencas_respiratorias": ("SESAI · doenças respiratórias", "Registros da saúde indígena sobre doenças respiratórias, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_doencas_zoonoticas": ("SESAI · doenças zoonóticas", "Registros da saúde indígena sobre doenças zoonóticas, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_hepatites_virais": ("SESAI · hepatites virais", "Registros da saúde indígena sobre hepatites virais, por DSEI e polo base", G_IND, SESAI, "saude"),
    "saude_indigena_sesai_obitos": ("SESAI · óbitos", "Registros da saúde indígena sobre óbitos, por DSEI e polo base", G_IND, SESAI, "saude"),
    # Leva 5 de outubro/2026
    "esus_notifica_chagas_cronica": ("Doença de Chagas crônica (e-SUS Notifica)", "Notificações de Chagas crônica com exames, comorbidades e tratamento, desde 2023", G_FTP, DTS, "saude"),
    "siscan_csv": ("SISCAN · arquivos CSV", "Exames de rastreamento de câncer de colo e mama do SISCAN atual, por exame e por paciente, 2013 a 2025", G_FTP, DTS, "saude"),
    "pni_cobertura_vacinal_residencia": ("Cobertura vacinal por residência", "Doses, população-alvo e cobertura por município de residência e imunobiológico, desde 2015", G_VAC, PNI_M, "saude"),
    "ibge_obitos_fetais_rc": ("Registro Civil: óbitos fetais", "Óbitos fetais por residência da mãe, idade da mãe e duração da gestação, desde 2003", G_IBGE, "IBGE", "pop"),
    "ibge_obitos_residencia_rc": ("Registro Civil: óbitos por residência", "Óbitos por residência do falecido, sexo, idade e natureza do óbito, desde 2003", G_IBGE, "IBGE", "pop"),
    "ibge_censo_obitos": ("Censo: óbitos de moradores", "Óbitos de moradores entre agosto de 2021 e julho de 2022 por sexo, idade e mês, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_autismo": ("Censo: diagnóstico de autismo", "Pessoas com diagnóstico de autismo por sexo e grupo de idade, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_dificuldade_funcional": ("Censo: dificuldades funcionais", "Pessoas por tipo e grau de dificuldade funcional, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo2022_amostra": ("Censo 2022 · amostra", "Microdados da amostra por UF: pessoas, domicílios, famílias e mortalidade, com pesos", G_INQ, "IBGE", "pop"),
    "ibge_pnad_covid19": ("PNAD COVID-19", "Microdados mensais de maio a novembro de 2020: sintomas, atendimento, testagem, trabalho e auxílios", G_INQ, "IBGE", "saude"),
    "ibge_pnad_saude": ("PNAD · suplemento de saúde", "Microdados da PNAD anual de 1998, 2003 e 2008 com morbidade, plano de saúde e uso de serviços", G_INQ, "IBGE", "saude"),
    "inpe_area_queimada_biomas": ("Área queimada por bioma", "Área queimada mensal em km² por bioma, produto AQ1km, desde 2002", G_AMB, "INPE", "clima"),
    "inpe_sisam": ("SISAM · qualidade do ar modelada", "Poluentes e meteorologia a cada 6 horas por município, estimativa de modelo, 2000 a 2019", G_AMB, "INPE", "clima"),
    "mgdi_cancer_colo_mama": ("Câncer de colo e mama · indicadores", "Citopatológicos, mamografias, serviços habilitados e recursos por município e mês, desde 2016", G_AS, MS, "saude"),
    "mgdi_cirurgias_especialistas": ("Agora Tem Especialistas · cirurgias", "Cirurgias eletivas previstas e realizadas por UF e mês, 2023 a 2025", G_AS, MS, "saude"),
    "mgdi_equidade": ("Equidade · indicadores", "Indicadores de saúde da população negra, indígena e da pessoa com deficiência", G_AS, MS, "saude"),
    "mgdi_residencias_saude": ("Pró-Residência · indicadores", "Programas, ingressantes, ativos e egressos das residências em saúde por UF e ano, desde 2010", G_OUT, MS, "saude"),
    "mgdi_rnds": ("RNDS · indicadores", "Registros recebidos pela Rede Nacional de Dados em Saúde por tipo e UF", G_OUT, MS, "saude"),
    "mgdi_saude_bucal_fluoretacao": ("Saúde bucal e fluoretação · indicadores", "Repasses de custeio de CEO, UOM e equipes de saúde bucal e vigilância da fluoretação da água", G_AP, APS, "saude"),
    "mds_misocial": ("MI Social", "Indicadores municipais mensais de Bolsa Família, CadÚnico, BPC, condicionalidades e SUAS, desde 2003", G_MDS, "MDS, Ministério do Desenvolvimento e Assistência Social", "pop"),
    # Leva 6 (onda 1) de outubro/2026
    "ibge_pam_lavouras": ("PAM · lavouras", "Produção agrícola municipal: área, quantidade, rendimento e valor por produto, desde 1974", G_AGR, "IBGE", "pop"),
    "ibge_ppm_rebanhos": ("PPM · rebanhos", "Efetivo dos rebanhos por município e tipo, desde 1974", G_AGR, "IBGE", "pop"),
    "ibge_ppm_aquicultura": ("PPM · aquicultura", "Produção da aquicultura por município e espécie, desde 2013", G_AGR, "IBGE", "pop"),
    "ibge_ppm_producao_animal": ("PPM · produção de origem animal", "Leite, ovos, mel, lã e casulos por município, desde 1974", G_AGR, "IBGE", "pop"),
    "ibge_pevs_extracao_vegetal": ("PEVS · extração vegetal", "Produção da extração vegetal por município e produto, desde 1986", G_AGR, "IBGE", "clima"),
    "ibge_pevs_silvicultura": ("PEVS · silvicultura", "Produção da silvicultura por município e produto, desde 1986", G_AGR, "IBGE", "clima"),
    "ibge_censo_agro_2017_agrotoxicos": ("Censo Agro 2017 · agrotóxicos", "Estabelecimentos que usaram agrotóxicos, com orientação técnica e uso de EPI, 2017", G_AGR, "IBGE", "saude"),
    "ibge_censo_agro_2017_estabelecimentos": ("Censo Agro 2017 · estabelecimentos", "Número e área dos estabelecimentos por condição legal das terras, 2017", G_AGR, "IBGE", "pop"),
    "ibge_censo_agro_2017_produtor": ("Censo Agro 2017 · produtor", "Perfil do produtor: sexo, idade, cor ou raça, escolaridade e associativismo, 2017", G_AGR, "IBGE", "pop"),
    "ibge_censo_rendimento": ("Censo: rendimento do trabalho", "Rendimento médio e mediano por sexo, cor ou raça, instrução e previdência, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_frequencia_escolar": ("Censo: frequência escolar", "Taxa bruta de frequência escolar por idade, sexo e cor ou raça, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_censo_fecundidade": ("Censo: filhos tidos nascidos vivos", "Mulheres e filhos tidos por grupo de idade, instrução e cor ou raça, 2022", G_IBGE, "IBGE", "pop"),
    "sim_obitos_exterior": ("SIM · óbitos de residentes no exterior", "Declarações de óbito ocorridas no Brasil de residentes no exterior, arquivo nacional por ano", G_FTP, DTS, "saude"),
    "anvisa_hemoprod": ("ANVISA · Hemoprod", "Produção hemoterápica declarada pelos serviços de hemoterapia, com coleta, processamento e distribuição", G_ANV, ANV, "saude"),
    "anvisa_nucleos_seguranca_paciente": ("ANVISA · núcleos de segurança do paciente", "Núcleos de segurança do paciente cadastrados pelos serviços de saúde", G_ANV, ANV, "saude"),
    "anvisa_produtos_saude_registrados": ("ANVISA · produtos para saúde registrados", "Registros de produtos para saúde com empresa, classe de risco e situação", G_ANV, ANV, "saude"),
    "anvisa_produtos_saude_modelos": ("ANVISA · produtos para saúde, modelos", "Modelos e apresentações dos produtos para saúde registrados", G_ANV, ANV, "saude"),
    "anvisa_produtos_irregulares": ("ANVISA · produtos irregulares", "Produtos com medida sanitária de proibição, com empresa investigada", G_ANV, ANV, "saude"),
    "sgb_risco_geologico": ("SGB · risco geológico", "Setorização de áreas de risco geológico com grau de risco e tipo de processo, em polígonos", G_TER, "SGB, Serviço Geológico do Brasil", "clima"),
    "sgb_suscetibilidade": ("SGB · suscetibilidade", "Cartas de suscetibilidade a movimentos de massa e inundação, camadas com mais de 400 mil feições", G_TER, "SGB, Serviço Geológico do Brasil", "clima"),
    "funai_terras_indigenas": ("FUNAI · terras indígenas", "Limites das terras indígenas por fase do procedimento, em polígonos", G_TER, "FUNAI, Fundação Nacional dos Povos Indígenas", "pop"),
    "funai_aldeias": ("FUNAI · aldeias", "Localização das aldeias indígenas, em pontos", G_TER, "FUNAI, Fundação Nacional dos Povos Indígenas", "pop"),
    "mte_novo_caged_movimentacoes": ("Novo CAGED · movimentações", "Admissões e desligamentos do emprego formal por mês, desde 2020", G_TRB, MTE, "pop"),
    "mte_novo_caged_fora_prazo": ("Novo CAGED · fora do prazo", "Movimentações declaradas fora do prazo, por mês, desde 2020", G_TRB, MTE, "pop"),
    "mte_novo_caged_exclusoes": ("Novo CAGED · exclusões", "Movimentações excluídas pelos declarantes, por mês, desde 2020", G_TRB, MTE, "pop"),
    "mte_rais_vinculos": ("RAIS · vínculos", "Vínculos de emprego formal por ano, 62 colunas, mais de 4 GB comprimidos por ano", G_TRB, MTE, "pop"),
    "mte_rais_estabelecimentos": ("RAIS · estabelecimentos", "Estabelecimentos com vínculos de emprego formal, por ano", G_TRB, MTE, "pop"),
    "ibama_rapp_emissoes_atmosfericas": ("IBAMA · RAPP, emissões atmosféricas", "Emissões de poluentes atmosféricos declaradas no relatório anual de atividades potencialmente poluidoras", G_TER, IBAMA, "clima"),
    "ibama_rapp_efluentes_liquidos": ("IBAMA · RAPP, efluentes líquidos", "Efluentes líquidos declarados no relatório anual de atividades potencialmente poluidoras", G_TER, IBAMA, "san"),
    "ibama_autos_infracao": ("IBAMA · autos de infração", "Autos de infração ambiental com infrator, enquadramento, multa e local", G_TER, IBAMA, "clima"),
    "ibama_termos_embargo": ("IBAMA · termos de embargo", "Termos de embargo de áreas e atividades com infrator e local", G_TER, IBAMA, "clima"),
    "mdhc_disque100": ("Disque 100", "Denúncias de violações de direitos humanos por semestre, com vítima, suspeito e local", G_SEG, "MDHC, Ministério dos Direitos Humanos e da Cidadania", "pop"),
    "senappen_sisdepen": ("SISDEPEN · sistema prisional", "Informações do Infopen por unidade prisional e ciclo, de 1.117 a 1.737 colunas", G_SEG, "SENAPPEN, Secretaria Nacional de Políticas Penais", "pop"),
    "isp_rj_delegacias_mensal": ("ISP-RJ · delegacias", "Indicadores de criminalidade por delegacia (CISP) e mês, desde 2003", G_SEG, "ISP-RJ, Instituto de Segurança Pública do Rio de Janeiro", "pop"),
    "isp_rj_municipios_mensal": ("ISP-RJ · municípios", "Indicadores de criminalidade por município e mês, desde 2003", G_SEG, "ISP-RJ, Instituto de Segurança Pública do Rio de Janeiro", "pop"),
    "detran_sp_infosiga_sinistros": ("Infosiga SP · sinistros", "Sinistros de trânsito do estado de São Paulo, desde 2015", G_EST, "Detran-SP, Infosiga", "saude"),
    "detran_sp_infosiga_pessoas": ("Infosiga SP · pessoas", "Pessoas envolvidas em sinistros de trânsito do estado de São Paulo, desde 2015", G_EST, "Detran-SP, Infosiga", "saude"),
    "detran_sp_infosiga_veiculos": ("Infosiga SP · veículos", "Veículos envolvidos em sinistros de trânsito do estado de São Paulo, desde 2015", G_EST, "Detran-SP, Infosiga", "pop"),
    "transferegov_transferencias_especiais": ("Transferegov · transferências especiais", "Emendas Pix: planos de ação, beneficiários, execução e dados bancários, em 14 tabelas", G_INV, "Transferegov, Ministério da Gestão e da Inovação", "pop"),
    "transferegov_fundo_a_fundo": ("Transferegov · fundo a fundo", "Transferências fundo a fundo: programas, repasses e planos de ação, em 21 tabelas", G_INV, "Transferegov, Ministério da Gestão e da Inovação", "saude"),
    "obrasgov_projetos_investimento": ("Obrasgov · projetos de investimento", "Projetos de investimento federal com execução física e financeira", G_INV, "Obrasgov, Ministério da Gestão e da Inovação", "pop"),
    "ipeadata_series": ("IPEADATA · séries selecionadas", "Séries selecionadas de 41 temas sem par na fonte primária, incluindo o Atlas da Violência", G_INV, "IPEA, Instituto de Pesquisa Econômica Aplicada", "pop"),
    "ipeadata_metadados": ("IPEADATA · catálogo de séries e territórios", "Catálogo de séries, temas e territórios do IPEADATA", G_INV, "IPEA, Instituto de Pesquisa Econômica Aplicada", "pop"),
    "cvesp_sifilis_congenita": ("CVE-SP · sífilis congênita", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 2007", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "cvesp_sifilis_gestante": ("CVE-SP · sífilis em gestante", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 2007", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "cvesp_sifilis_adquirida": ("CVE-SP · sífilis adquirida", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 2007", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "cvesp_hiv_gestante": ("CVE-SP · HIV em gestante", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 2002", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "cvesp_aids_adulto": ("CVE-SP · aids em adultos", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 1980", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "cvesp_hiv": ("CVE-SP · infecção pelo HIV", "Casos por município de residência e ano de notificação, estado de São Paulo, desde 2000", G_EST, "CVE-SP, Centro de Vigilância Epidemiológica", "saude"),
    "rio_iqar_diario": ("Rio de Janeiro · IQAR diário", "Índice de Qualidade do Ar por estação e poluente, desde 2017 (a camada parou de ser atualizada em 2024)", G_EST, "Prefeitura do Rio de Janeiro", "clima"),
    # Leva 6 (onda 2) de novembro/2026
    "cgu_novo_bolsa_familia": ("Novo Bolsa Família · pagamentos", "Pagamentos mensais por município e favorecido, desde março de 2023 (traz CPF mascarado e NIS)", G_MDS, "CGU, Portal da Transparência", "pop"),
    "cgu_bpc": ("BPC · pagamentos", "Pagamentos mensais do Benefício de Prestação Continuada por município e beneficiário, desde 2019 (traz CPF mascarado e NIS)", G_MDS, "CGU, Portal da Transparência", "pop"),
    "cgu_despesas_execucao": ("Despesas executadas da União", "Empenho, liquidação e pagamento por órgão, função, programa e favorecido, por mês desde 2014", G_INV, "CGU, Portal da Transparência", "pop"),
    "cgu_transferencias": ("Transferências de recursos da União", "Transferências a estados, municípios e outros favorecidos, por tipo, órgão e programa, por mês desde 2014", G_INV, "CGU, Portal da Transparência", "pop"),
    "cgu_emendas_parlamentares": ("Emendas parlamentares", "Emendas, convênios ligados a elas e pagamentos por favorecido, em três arquivos", G_INV, "CGU, Portal da Transparência", "pop"),
    "compras_gov_catmat_saude": ("CATMAT · materiais de saúde", "Catálogo de materiais do grupo 65 (equipamentos e artigos médicos, dentários e veterinários), mais de 100 mil itens", G_INV, "Compras.gov.br, Ministério da Gestão e da Inovação", "saude"),
    "pncp_contratacoes": ("PNCP · contratações", "Contratações publicadas no Portal Nacional de Contratações Públicas, por período e modalidade", G_INV, "PNCP, Ministério da Gestão e da Inovação", "pop"),
    "ibge_censo2022_setores": ("Censo 2022 · agregados por setor", "Agregados do Censo 2022 por setor censitário, município, bairro ou distrito, em 12 temas", G_IBGE, "IBGE", "pop"),
    "ibge_censo2022_renda_responsavel": ("Censo 2022 · rendimento do responsável", "Rendimento do responsável por domicílio, por setor censitário ou nível agregado, 2022", G_IBGE, "IBGE", "pop"),
    "ibge_munic": ("MUNIC 2024 · perfil dos municípios", "Pesquisa de Informações Básicas Municipais: gestão, habitação, transporte, informática e outros blocos, em dez abas", G_IBGE, "IBGE", "pop"),
    "ibge_projecoes_populacao_2024": ("Projeções da população · revisão 2024", "Projeções da população por sexo e idade, com nascimentos e óbitos, para o Brasil e as UFs, em cinco tabelas", G_IBGE, "IBGE", "pop"),
    "inep_ideb_municipios": ("IDEB · municípios", "Índice de Desenvolvimento da Educação Básica por município e etapa, bienal de 2019 a 2025", G_EDU, "INEP, Instituto Nacional de Estudos e Pesquisas Educacionais Anísio Teixeira", "pop"),
    "mapbiomas_cobertura_municipios": ("MapBiomas · cobertura e uso da terra", "Área de cada classe de cobertura e uso da terra por município, de 1985 a 2025, coleção 11 (fonte secundária, CC BY 4.0)", G_TER, "MapBiomas", "clima"),
    "mapbiomas_vegetacao_secundaria_municipios": ("MapBiomas · vegetação secundária", "Área de vegetação primária e secundária por município e ano, de 1985 a 2025, coleção 11 (fonte secundária, CC BY 4.0)", G_TER, "MapBiomas", "clima"),
    "mdhc_ligue180": ("Ligue 180", "Atendimentos da Central de Atendimento à Mulher por semestre, de 2020 a 1S2024, com perfil de vítima e suspeito", G_SEG, "MDHC, Ministério dos Direitos Humanos e da Cidadania", "pop"),
    "ssp_sp_dados_criminais": ("SSP-SP · dados criminais", "Boletins de ocorrência do estado de São Paulo, por ano desde 2022, com local, natureza e município", G_EST, "SSP-SP, Secretaria da Segurança Pública de São Paulo", "pop"),
    # Registro em novembro/2026: CKAN federal e estadual, CNPJ e SICOR (leva 6, onda 2)
    "mma_unidades_conservacao": ("CNUC · unidades de conservação", "Cadastro das unidades de conservação federais, estaduais e municipais, com categoria, área por bioma e órgão gestor, uma edição por semestre desde 2018", G_TER, "MMA, Ministério do Meio Ambiente e Mudança do Clima", "clima"),
    "mma_especies_ameacadas": ("MMA · espécies ameaçadas", "Listas nacionais oficiais de espécies da fauna e da flora ameaçadas de extinção, a partir da edição de 2014, uma por arquivo", G_TER, "MMA, Ministério do Meio Ambiente e Mudança do Clima", "clima"),
    "inss_cat": ("INSS · comunicações de acidente de trabalho", "Acidentes de trabalho comunicados por mês, com agente causador, CID-10, CBO, CNAE, parte do corpo e município, desde junho de 2023 (traz data de nascimento do acidentado e, para empregador pessoa física, o CPF)", G_PREV, INSS, "saude"),
    "inss_beneficios_concedidos": ("INSS · benefícios concedidos", "Benefícios previdenciários e assistenciais concedidos por mês, com espécie, CID, município de residência e ramo de atividade, desde junho de 2023 (traz data de nascimento)", G_PREV, INSS, "pop"),
    "inss_beneficios_mantidos": ("INSS · benefícios mantidos", "Estoque mensal de benefícios ativos e suspensos, com espécie, CID-10, município do titular e renda mensal, desde 2023 (um zip de centenas de MB por mês; traz data de nascimento)", G_PREV, INSS, "pop"),
    "inss_beneficios_cessados": ("INSS · benefícios cessados", "Benefícios cessados até cada mês, com motivo da cessação, espécie, CID-10 e município do titular, desde 2023 (zip de mais de 3 GB por mês; traz data de nascimento)", G_PREV, INSS, "pop"),
    "inss_beneficios_indeferidos": ("INSS · benefícios indeferidos", "Requerimentos indeferidos por mês, com espécie, motivo do indeferimento, UF e ramo de atividade, desde junho de 2023 (traz data de nascimento)", G_PREV, INSS, "pop"),
    "senatran_renaest": ("RENAEST · acidentes de trânsito", "Acidentes, vítimas e tipos de veículo registrados pelas UFs, desde 2018, em um zip mensal acumulado de cerca de 500 MB com quatro tabelas", G_TRN, SENATRAN, "saude"),
    "bndes_operacoes_financiamento": ("BNDES · operações de financiamento", "Operações indiretas automáticas (CSV de 1,2 GB) e não automáticas, com cliente, município, valor, produto e setor CNAE (traz o nome do cliente)", G_ECOA, BNDES, "pop"),
    "bndes_desembolsos_mensais": ("BNDES · desembolsos mensais", "Desembolsos por mês desde 2002, por forma de apoio, município, setor e porte da empresa, em dado agregado", G_ECOA, BNDES, "pop"),
    "mapa_agrofit": ("MAPA · AGROFIT, agrotóxicos registrados", "Produtos formulados e técnicos registrados, por marca, cultura e praga, com ingrediente ativo, classe toxicológica e titular do registro", G_AGM, MAPA, "saude"),
    "mapa_sif": ("MAPA · Serviço de Inspeção Federal", "Abates, condenações de carcaças, doenças por procedência e estabelecimentos habilitados no SIF, em onze arquivos", G_AGM, MAPA, "saude"),
    "mapa_sipeagro": ("MAPA · SIPEAGRO", "Estabelecimentos registrados por área de atuação (fertilizantes, produto veterinário, alimentação animal, vinhos e bebidas e outras), em dez arquivos", G_AGM, MAPA, "pop"),
    "receita_cnpj_estabelecimentos": ("CNPJ · estabelecimentos", "Cadastro de matrizes e filiais com situação cadastral, CNAE, endereço, telefone e e-mail, por competência mensal desde maio de 2023 (traz dado de contato)", G_ECOA, RFB, "pop"),
    "receita_cnpj_empresas": ("CNPJ · empresas", "Razão social, natureza jurídica, capital social e porte por CNPJ básico, por competência mensal desde maio de 2023", G_ECOA, RFB, "pop"),
    "receita_cnpj_socios": ("CNPJ · sócios", "Quadro societário com nome do sócio, CPF parcial, qualificação e representante legal, por competência mensal desde maio de 2023", G_ECOA, RFB, "pop"),
    "receita_cnpj_simples": ("CNPJ · Simples Nacional e MEI", "Opção pelo Simples Nacional e pelo MEI por CNPJ básico, com datas de opção e de exclusão, por competência mensal desde maio de 2023", G_ECOA, RFB, "pop"),
    "receita_cnpj_tabelas": ("CNPJ · tabelas de domínio", "CNAE, municípios pelo código da Receita, naturezas jurídicas, qualificações, países e motivos de situação cadastral", G_ECOA, RFB, "pop"),
    "recife_dengue": ("Recife · dengue", "Casos notificados em registro individual (leiaute SINAN), com bairro, logradouro e CEP de residência, de 2013 a 2025", G_EST2, PREF_RECIFE, "saude"),
    "recife_chikungunya": ("Recife · chikungunya", "Casos confirmados em registro individual (leiaute SINAN), com bairro, logradouro e CEP de residência, de 2015 a 2025", G_EST2, PREF_RECIFE, "saude"),
    "recife_zika": ("Recife · zika", "Casos confirmados em registro individual (leiaute SINAN), com bairro, logradouro e CEP de residência, de 2015 a 2025", G_EST2, PREF_RECIFE, "saude"),
    "poa_gercon_consultas": ("Porto Alegre · GERCON, consultas especializadas", "Fila de consultas especializadas, uma linha por solicitação, de 2017 a 2026, com especialidade, CID, dias de espera e situação da agenda (paciente pseudonimizado; cerca de 3,3 GB no total)", G_EST2, PREF_POA, "saude"),
    "fhemig_indicadores_hospitalares": ("FHEMIG · indicadores hospitalares", "Indicadores por unidade e mês dos hospitais da fundação (internações, óbitos, partos, giro de leitos, permanência), em 27 conjuntos", G_EST2, FHEMIG, "saude"),
    "mg_hanseniase": ("Minas Gerais · hanseníase", "Casos notificados de residentes em Minas Gerais (espelho do SINAN), com município e data de nascimento, atualização semanal", G_EST2, SES_MG, "saude"),
    "mg_aids_hiv": ("Minas Gerais · aids e HIV", "Casos notificados de residentes em Minas Gerais (espelho do SINAN), com município e data de nascimento, atualização semanal", G_EST2, SES_MG, "saude"),
    "mg_tuberculose": ("Minas Gerais · tuberculose", "Casos notificados de residentes em Minas Gerais (espelho do SINAN), com município e data de nascimento, atualização semanal", G_EST2, SES_MG, "saude"),
    "mg_acidentes_transporte": ("Minas Gerais · óbitos por acidentes de transporte", "Óbitos por acidentes de transporte terrestre (SIM) com município, CID-10 da causa básica, sexo, raça ou cor e idade, atualização semanal", G_EST2, SES_MG, "saude"),
    "bcb_sicor_custeio_municipio": ("SICOR · crédito rural de custeio", "Contratos de custeio por município e produto, por mês de emissão desde 2013", G_AGM, BCB, "pop"),
    "bcb_sicor_investimento_municipio": ("SICOR · crédito rural de investimento", "Contratos de investimento por município e produto, por mês de emissão desde 2013", G_AGM, BCB, "pop"),
    "bcb_sicor_comercializacao_uf": ("SICOR · crédito rural de comercialização", "Contratos de comercialização por UF e produto, por mês de emissão desde 2013", G_AGM, BCB, "pop"),
    # Registro em novembro/2026: códigos de referência, SIAB e HIPERDIA, preços do IBGE, histórico do MTE,
    # educação, SEADE, SES-GO e inquéritos de saúde (leva 7)
    "ibge_localidades_municipios": ("IBGE · localidades, municípios", "Municípios do Brasil com UF, região, micro e mesorregião, região imediata e intermediária, como a API de localidades do IBGE publica", G_REF, "IBGE", "pop"),
    "ibge_localidades_distritos": ("IBGE · localidades, distritos", "Distritos do Brasil com o município, a UF e as regiões geográficas a que pertencem, pela API de localidades do IBGE", G_REF, "IBGE", "pop"),
    "sigtap_tabela_unificada": ("SIGTAP · Tabela Unificada do SUS", "Tabela Unificada de Procedimentos, Medicamentos e OPM do SUS (SIGTAP), por competência: procedimentos, CID, ocupação, registro, modalidade, habilitação e compatibilidades", G_REF, DTS, "saude"),
    "cid10_datasus": ("CID-10 · DATASUS", "Classificação Estatística Internacional de Doenças (CID-10) do DATASUS: capítulos, grupos, categorias, subcategorias e morfologia de neoplasias (CID-O)", G_REF, DTS, "saude"),
    "cnae_subclasses": ("CNAE · subclasses", "CNAE 2.x em nível de subclasse (7 dígitos), com classe, grupo, divisão e seção, pela API da CONCLA/IBGE", G_REF, CONCLA, "pop"),
    "cnae_classes": ("CNAE · classes", "CNAE 2.x em nível de classe (5 dígitos), com grupo, divisão e seção, pela API da CONCLA/IBGE", G_REF, CONCLA, "pop"),
    "tse_municipios_ibge": ("TSE · códigos de município (TSE e IBGE)", "Equivalência entre o código de município do TSE e o do IBGE, com os nomes e as UFs", G_REF, TSE, "pop"),
    "siab_situacao_saude": ("SIAB · situação de saúde", "Situação de saúde acompanhada pelas equipes do SIAB, por município e mês, de 1998 a 2015: nascidos vivos, óbitos infantis, internações, gestantes e crianças acompanhadas, hipertensos e diabéticos", G_AP, DTS, "saude"),
    "siab_producao_marcadores": ("SIAB · produção e marcadores", "Produção e marcadores da atenção básica (SIAB), por município e mês, de 1998 a 2015: consultas por faixa etária e profissional, visitas e encaminhamentos", G_AP, DTS, "saude"),
    "siab_cadastro_familiar": ("SIAB · cadastro familiar", "Cadastramento familiar do SIAB por município, de 1998 a 2015: famílias e pessoas por sexo e faixa etária", G_AP, DTS, "saude"),
    "siab_saneamento": ("SIAB · saneamento das famílias", "Condições de saneamento das famílias cadastradas no SIAB por município, de 1998 a 2015: água, lixo, esgoto, energia e tipo de casa", G_AP, DTS, "saude"),
    "hiperdia_cadastro": ("HIPERDIA · cadastro de hipertensos e diabéticos", "Cadastro de hipertensos e diabéticos no SUS (HIPERDIA) por município e mês, de 2002 a abril de 2013", G_AP, DTS, "saude"),
    "ibge_ipca_serie": ("IPCA · série nacional", "Índice nacional de preços ao consumidor amplo: número-índice (base dezembro de 1993 = 100) e variação mensal, em três e seis meses, no ano e em doze meses, desde 1979", G_IBGE, "IBGE", "pop"),
    "ibge_inpc_serie": ("INPC · série nacional", "Índice nacional de preços ao consumidor das famílias com renda de 1 a 5 salários mínimos: número-índice e variações mensal, no ano e em doze meses, desde 1979", G_IBGE, "IBGE", "pop"),
    "ibge_ipca15_serie": ("IPCA-15 · série nacional", "IPCA-15, a prévia do IPCA: número-índice e variações mensal, no ano e em doze meses, desde 2000", G_IBGE, "IBGE", "pop"),
    "ibge_ipca_grupos": ("IPCA · grupos, subgrupos e itens", "IPCA por grupos, subgrupos, itens e subitens, com variação mensal, no ano, em doze meses e peso, para o Brasil, as capitais e as regiões metropolitanas, desde 2006", G_IBGE, "IBGE", "pop"),
    "ibge_inpc_grupos": ("INPC · grupos, subgrupos e itens", "INPC por grupos, subgrupos, itens e subitens, com variação mensal, no ano, em doze meses e peso, para o Brasil, as capitais e as regiões metropolitanas, desde 2012", G_IBGE, "IBGE", "pop"),
    "ibge_ipca15_grupos": ("IPCA-15 · grupos, subgrupos e itens", "IPCA-15 por grupos, subgrupos, itens e subitens, com variação mensal, no ano, em doze meses e peso, para o Brasil, as capitais e as regiões metropolitanas, desde 2012", G_IBGE, "IBGE", "pop"),
    "ibge_munic_edicoes": ("MUNIC · edições de 2018 a 2025", "Pesquisa de Informações Básicas Municipais nas edições de 2018, 2019, 2020, 2021, 2023 e 2025 (a de 2024 é outra entrada), com uma aba por bloco temático e uma linha por município", G_IBGE, "IBGE", "pop"),
    "ibge_estadic": ("ESTADIC · perfil dos estados", "Pesquisa de Informações Básicas Estaduais nas edições de 2018 a 2021 e de 2023 a 2025, com uma aba por bloco temático e uma linha por UF", G_IBGE, "IBGE", "pop"),
    "ibge_munic_saneamento": ("MUNIC · suplementos de saneamento básico", "Suplementos de saneamento da MUNIC: 2017 (água e esgoto) e 2023 (dados gerais, resíduos sólidos e drenagem), uma linha por município", G_IBGE, "IBGE", "san"),
    "ibge_censo2010_amostra": ("Censo 2010 · amostra", "Microdados da amostra do Censo Demográfico 2010 por UF: domicílios, pessoas, emigração e mortalidade, com pesos amostrais", G_INQ, "IBGE", "pop"),
    "ibge_censo2000_amostra": ("Censo 2000 · amostra", "Microdados da amostra do Censo Demográfico 2000 por UF: domicílios, famílias e pessoas, com pesos amostrais", G_INQ, "IBGE", "pop"),
    "mte_rais_vinculos_historico": ("RAIS · vínculos de 1985 a 2022", "Vínculos de emprego formal da RAIS de 1985 a 2022, no leiaute anterior ao de 2023, com um arquivo por UF até 2017 e por região de 2018 em diante, sem CPF, nome nem PIS", G_TRB, MTE, "pop"),
    "mte_rais_estabelecimentos_historico": ("RAIS · estabelecimentos de 1985 a 2022", "Estabelecimentos da RAIS de 1985 a 2022, no leiaute anterior ao de 2023: CNAE, município, natureza jurídica, tamanho e quantidade de vínculos, sem CNPJ", G_TRB, MTE, "pop"),
    "mte_caged_antigo": ("CAGED antigo · movimentações de 2007 a 2019", "Admissões e desligamentos do emprego formal celetista de 2007 a 2019, no leiaute anterior ao Novo CAGED", G_TRB, MTE, "pop"),
    "mte_caged_antigo_ajustes": ("CAGED antigo · ajustes de 2002 a 2019", "Movimentações do CAGED antigo declaradas fora do prazo, de 2002 a 2019", G_TRB, MTE, "pop"),
    "inep_taxas_rendimento": ("INEP · taxas de rendimento", "Taxas de aprovação, reprovação e abandono por escola, município e UF, a partir de 2012", G_EDU, INEP, "pop"),
    "inep_distorcao_idade_serie": ("INEP · distorção idade-série", "Percentual de alunos com dois anos ou mais de atraso por escola, município e UF, a partir de 2012", G_EDU, INEP, "pop"),
    "inep_adequacao_formacao_docente": ("INEP · adequação da formação docente", "Percentual de disciplinas com docente de formação adequada, por escola, município e UF, a partir de 2013", G_EDU, INEP, "pop"),
    "inep_inse": ("INEP · Indicador de Nível Socioeconômico (INSE)", "Indicador de Nível Socioeconômico por escola, município, UF e Brasil, nos ciclos do Saeb de 2019, 2021 e 2023, com o dicionário de cada nível", G_EDU, INEP, "pop"),
    "inep_esforco_docente": ("INEP · esforço docente", "Indicador de esforço docente por escola, município e UF, a partir de 2013", G_EDU, INEP, "pop"),
    "inep_regularidade_docente": ("INEP · regularidade do corpo docente", "Indicador de regularidade do corpo docente por escola, município e UF, a partir de 2013", G_EDU, INEP, "pop"),
    "inep_complexidade_gestao": ("INEP · complexidade de gestão da escola", "Indicador de complexidade de gestão da escola, por escola, município e UF, a partir de 2013", G_EDU, INEP, "pop"),
    "inep_alunos_por_turma": ("INEP · alunos por turma", "Média de alunos por turma por escola, município e UF, a partir de 2012", G_EDU, INEP, "pop"),
    "inep_horas_aula": ("INEP · horas-aula diárias", "Média de horas-aula diárias por escola, município e UF, a partir de 2012", G_EDU, INEP, "pop"),
    "inep_docentes_curso_superior": ("INEP · docentes com curso superior", "Percentual de docentes com curso superior por escola, município e UF, a partir de 2011", G_EDU, INEP, "pop"),
    "inep_censo_escolar_matricula": ("Censo Escolar · matrículas", "Tabela de matrículas do Censo Escolar de 2025, por escola, em contagens agregadas", G_EDU, INEP, "pop"),
    "inep_censo_escolar_docente": ("Censo Escolar · docentes", "Tabela de docentes do Censo Escolar de 2025, por escola, em contagens agregadas", G_EDU, INEP, "pop"),
    "inep_censo_escolar_turma": ("Censo Escolar · turmas", "Tabela de turmas do Censo Escolar de 2025, por escola, em contagens agregadas", G_EDU, INEP, "pop"),
    "inep_censo_escolar_gestor": ("Censo Escolar · gestores escolares", "Tabela de gestores escolares do Censo Escolar de 2025, por escola, em contagens agregadas", G_EDU, INEP, "pop"),
    "inep_censo_escolar_curso_tecnico": ("Censo Escolar · cursos técnicos", "Tabela de cursos técnicos do Censo Escolar de 2025, por escola, em contagens agregadas", G_EDU, INEP, "pop"),
    "inep_ideb_escolas": ("IDEB · escolas", "IDEB por escola, nos anos iniciais, nos anos finais e no ensino médio, ciclos de 2019 a 2025, com a série desde 2005", G_EDU, INEP, "pop"),
    "inep_ideb_brasil_ufs": ("IDEB · Brasil, regiões e UFs", "IDEB do Brasil, das regiões e das UFs por rede, ciclos de 2019 a 2025", G_EDU, INEP, "pop"),
    "siconfi_dca_anexos": ("SICONFI · DCA, todos os anexos", "Declaração de Contas Anuais de municípios, estados e União, com todos os anexos (I-AB, I-C, I-D, I-E, I-F, I-G e I-HI), desde 2013", G_INV, "Tesouro Nacional", "pop"),
    "siconfi_rreo_anexos": ("SICONFI · RREO, todos os anexos", "Relatório Resumido da Execução Orçamentária de municípios, estados e União, com todos os anexos, desde 2015", G_INV, "Tesouro Nacional", "pop"),
    "seade_obitos_sp_serie": ("SEADE · óbitos de SP, série histórica", "Óbitos do estado de São Paulo por município, ano (2000 a 2025), mês e área, sexo e faixa etária", G_EST, SEADE, "saude"),
    "seade_obitos_sp_ano_corrente": ("SEADE · óbitos de SP, ano corrente", "Óbitos do estado de São Paulo no ano corrente, por mês, com atualização mensal, e o arquivo muda de ano quando o ano vira", G_EST, SEADE, "saude"),
    "seade_nascidos_vivos_sp_serie": ("SEADE · nascidos vivos de SP, série histórica", "Nascidos vivos do estado de São Paulo por município e ano, a partir de 2000", G_EST, SEADE, "saude"),
    "seade_nascidos_vivos_sp_ano_corrente": ("SEADE · nascidos vivos de SP, ano corrente", "Nascidos vivos do estado de São Paulo no ano corrente, com atualização mensal, e o arquivo muda de ano quando o ano vira", G_EST, SEADE, "saude"),
    "seade_mortalidade_geral_sp": ("SEADE · mortalidade geral de SP", "Óbitos do estado de São Paulo por faixa etária, de 2000 a 2024", G_EST, SEADE, "saude"),
    "seade_mortalidade_infantil_sp": ("SEADE · mortalidade infantil de SP", "Mortalidade infantil do estado de São Paulo, a partir de 2000", G_EST, SEADE, "saude"),
    "seade_esperanca_vida_sp": ("SEADE · esperança de vida de SP", "Esperança de vida ao nascer no estado de São Paulo, por ano", G_EST, SEADE, "saude"),
    "seade_fecundidade_sp": ("SEADE · fecundidade de SP", "Fecundidade no estado de São Paulo, com a série por município a partir de 2000 e outros recortes", G_EST, SEADE, "saude"),
    "seade_saude_painel_sp": ("SEADE · painel de saúde de SP", "Painel de saúde do estado de São Paulo, com base no CNES de 2024", G_EST, SEADE, "saude"),
    "seade_ipvs_2022": ("SEADE · IPVS 2022", "Índice Paulista de Vulnerabilidade Social de 2022, com tabelas de população, domicílios e setores censitários", G_EST, SEADE, "saude"),
    "seade_ipvs_2010": ("SEADE · IPVS 2010", "Índice Paulista de Vulnerabilidade Social de 2010, por setor censitário, com 51 indicadores", G_EST, SEADE, "saude"),
    "ses_go_mapa_leitos": ("SES-GO · mapa de leitos", "Mapa de leitos hospitalares de Goiás, com atualização diária", G_GO, SES_GO, "saude"),
    "ses_go_dengue": ("SES-GO · dengue", "Casos de dengue notificados em Goiás, com os sorotipos, atualizados semanalmente, sem nome, CPF nem número de notificação", G_GO, SES_GO, "saude"),
    "ses_go_zika_chikungunya": ("SES-GO · zika e chikungunya", "Casos de zika e de chikungunya em Goiás, atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_arboviroses_internacao": ("SES-GO · internações por arboviroses", "Internações por arboviroses em Goiás, com o código da ficha de regulação (sem nome nem CPF), atualizadas semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_srag": ("SES-GO · síndrome respiratória aguda grave", "Casos de SRAG notificados em Goiás, com o número da notificação (sem nome nem CPF), atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_sindrome_gripal": ("SES-GO · síndrome gripal", "Casos de síndrome gripal notificados em Goiás, com o número da notificação e do GAL (sem nome nem CPF), atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_mortalidade": ("SES-GO · mortalidade", "Óbitos de Goiás em dado agregado, com atualização diária", G_GO, SES_GO, "saude"),
    "ses_go_hiv_aids": ("SES-GO · HIV e aids", "Casos de HIV e de aids em Goiás, em dado agregado, atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_sifilis": ("SES-GO · sífilis", "Casos de sífilis em Goiás, em dado agregado, atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_hepatites": ("SES-GO · hepatites virais", "Casos e óbitos por hepatites virais em Goiás, em dado agregado, atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_tuberculose": ("SES-GO · tuberculose", "Casos de tuberculose notificados em Goiás, com o número da notificação (sem nome nem CPF), atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_hanseniase": ("SES-GO · hanseníase", "Casos de hanseníase notificados em Goiás, com ocupação e município de residência, sem nome nem número de notificação, atualizados semanalmente", G_GO, SES_GO, "saude"),
    "ses_go_regulacao_indicadores": ("SES-GO · indicadores da regulação", "Indicadores de transparência da regulação de Goiás, em dado agregado, com atualização diária", G_GO, SES_GO, "saude"),
    "ses_go_oncologia": ("SES-GO · oncologia", "Atendimentos de oncologia em Goiás, individuais e agrupados, com município de residência, diagnóstico e tratamento, com data de nascimento e sem nome nem CPF", G_GO, SES_GO, "saude"),
    "iarc_ci5_xii": ("IARC · incidência de câncer em cinco continentes, vol. XII", "Incidência de câncer por registro de base populacional, volume XII do Cancer Incidence in Five Continents (IARC), em contagens por registro, sexo, idade e tipo de câncer. Uso não comercial com citação da fonte", G_IARC, IARC, "saude"),
    "iarc_monografias_classificacoes": ("IARC · classificação de agentes das Monografias", "Agentes avaliados nas Monografias do IARC e a classificação de cada um quanto à carcinogenicidade, volumes 1 a 142. Uso não comercial com citação da fonte", G_IARC, IARC, "saude"),
    "sb_brasil_1986": ("SB Brasil · levantamento de 1986", "Levantamento nacional de saúde bucal de 1986: uma planilha de crianças e outra de adultos e adolescentes, sem nome", G_INQ, MS, "saude"),
    "sb_brasil_1996": ("SB Brasil · levantamento de 1996", "Levantamento nacional de saúde bucal de 1996, com 32 colunas por registro, sem nome", G_INQ, DTS, "saude"),
    "sb_brasil_2003": ("SB Brasil · levantamento de 2003", "Levantamento nacional de saúde bucal de 2003 (SB Brasil), em cinco arquivos por região, com 243 colunas por registro, sem nome", G_INQ, MS, "saude"),
    "pnds_2006": ("PNDS · Pesquisa Nacional de Demografia e Saúde 2006", "Pesquisa Nacional de Demografia e Saúde da Criança e da Mulher de 2006: domicílios e pessoas, filhos, gravidezes, medicamentos e mulheres, com pesos amostrais, sem nome nem CPF", G_INQ, MS, "saude"),
    "covitel_2022": ("Covitel · inquérito de 2022", "Inquérito telefônico Covitel de 2022 sobre fatores de risco para doenças crônicas, com município, DDD e data da entrevista, sem nome. Licença não declarada pela origem", G_INQ, COVITEL, "saude"),
    "covitel_2023": ("Covitel · inquérito de 2023", "Inquérito telefônico Covitel de 2023 sobre fatores de risco para doenças crônicas, com município, DDD e data da entrevista, sem nome. Licença não declarada pela origem", G_INQ, COVITEL, "saude"),
    "cetic_tic_saude_estabelecimentos": ("Cetic.br · TIC Saúde, estabelecimentos", "Pesquisa TIC Saúde de 2025 com estabelecimentos de saúde: uso de tecnologias da informação e comunicação, em amostra, sem identificador direto (CC BY 4.0, com citação do Cetic.br/NIC.br)", G_INQ, CETIC, "saude"),
    "cetic_tic_domicilios": ("Cetic.br · TIC Domicílios", "Pesquisa TIC Domicílios de 2025 sobre acesso e uso da internet em domicílios e indivíduos, em amostra, sem identificador direto (CC BY 4.0, com citação do Cetic.br/NIC.br)", G_INQ, CETIC, "pop"),
    # Leva 8 (registro em dezembro/2026).
    "ine_cv_indicadores": ("INE Cabo Verde · indicadores", "Indicadores nacionais do Instituto Nacional de Estatística de Cabo Verde (população, preços, turismo, contas e outros), com valor, unidade, ano e período, desde 1990", G_INT, INE_CV, "pop"),
    "oms_gho": ("OMS · Global Health Observatory", "Indicadores de saúde por país (expectativa de vida, mortalidade infantil, neonatal e materna, cobertura de vacinas, tuberculose e malária), para Brasil e Cabo Verde por padrão", G_INT, OMS, "saude"),
    "banco_mundial_wdi": ("Banco Mundial · WDI", "Indicadores de população, saúde e renda dos World Development Indicators, para Brasil e Cabo Verde por padrão, desde 1960", G_INT, BM, "pop"),
    "onu_ods": ("ONU · Indicadores dos ODS, saúde", "Séries do Objetivo 3 dos ODS (mortalidade materna, de menores de 5 anos e neonatal, partos assistidos, tuberculose, HIV e DTP3), por país e dimensão, para Brasil e Cabo Verde por padrão", G_INT, ONU, "saude"),
    "era5_ponto": ("ERA5 · série horária de um ponto", "Série horária do ERA5 (reanálise do ECMWF/Copernicus) de um ponto da grade de 0,25°: temperatura, ponto de orvalho, precipitação, vento, pressão, nebulosidade e radiação, desde 1940", G_GRD, ECMWF, "clima"),
    "chirps_v3_diario": ("CHIRPS v3 · precipitação diária", "Precipitação diária de um ponto, em grade de 0,05° (60°S a 60°N), desde 1981; o CHC deriva o diário do total por pêntada e recomenda pêntada ou mês quando a análise permitir", G_GRD, CHC, "clima"),
    "chirps_v3_mensal": ("CHIRPS v3 · precipitação mensal", "Precipitação mensal de um ponto, em grade de 0,05° (60°S a 60°N), desde 1981", G_GRD, CHC, "clima"),
    "openaq_arquivo": ("OpenAQ · medições horárias", "Medições horárias de poluentes (PM2,5, PM10, O3, NO2, SO2 e CO) de estações escolhidas pelo código, do arquivo público do OpenAQ", G_GRD, OPENAQ, "clima"),
}

MODE_LABEL = {
    "opendatasus api": "API OpenDataSUS (DEMAS)",
    "datasus ftp": "FTP DATASUS (microdados)",
    "pysus ftp": "FTP DATASUS (microdados)",
    "ibge api": "API IBGE SIDRA",
    "nasa power api": "API NASA POWER",
    "nasa gpm api": "API NASA GPM",
    "nasa firms api": "API NASA FIRMS",
    "inpe queimadas api": "API INPE Queimadas",
    "gov.br crawl": "Crawler gov.br",
    "ana hidro api": "API ANA HidroWebService",
    "cetesb qualar api": "API CETESB QUALAR (ArcGIS)",
    "cetesb qualar auth": "QUALAR CETESB (autenticado)",
    "anvisa files": "Arquivos abertos ANVISA",
    "mma ckan files": "Dados abertos MMA (CKAN)",
    "siaps api": "API OpenDataSUS (DEMAS)",
    "svs files": "Arquivo aberto SVSA",
    "ibama files": "Dados abertos IBAMA",
    "demas s3 files": "Arquivos abertos DEMAS",
    "fns files": "Arquivos do Fundo Nacional de Saúde",
    "siconfi api": "API SICONFI (Tesouro)",
    "ibge microdados": "Microdados IBGE",
    "inpe terrabrasilis wfs": "WFS INPE TerraBrasilis",
    "siops tabnet": "TabNet SIOPS (DATASUS)",
    "prf drive files": "Arquivos abertos PRF",
    "inca rhc zip": "Integrador RHC (INCA)",
    "inep files": "Microdados INEP",
    "geo wfs": "WFS de dados geográficos (SGB e FUNAI)",
    "mte ftp files": "FTP do Ministério do Trabalho (arquivos 7z)",
    "mdhc files": "Dados abertos do MDHC",
    "senappen files": "Dados abertos da SENAPPEN",
    "isp rj files": "Dados abertos do ISP-RJ",
    "detran sp files": "Dados abertos do Infosiga (Detran-SP)",
    "transferegov api": "API Transferegov (PostgREST)",
    "obrasgov api": "API Obrasgov",
    "ipeadata api": "API IPEADATA (OData)",
    "cvesp tabnet": "TabNet do CVE-SP",
    "arcgis rest": "ArcGIS REST (Prefeitura do Rio)",
    "cgu files": "Portal da Transparência (zips mensais da CGU)",
    "compras api": "API Compras.gov.br",
    "pncp api": "API do PNCP",
    "ibge files": "Arquivos do FTP do IBGE",
    "mapbiomas files": "Planilhas públicas do MapBiomas",
    "ssp sp files": "Planilhas anuais da SSP-SP",
    "ckan files": "Portais CKAN de dados abertos",
    "receita webdav files": "WebDAV público da Receita Federal",
    "sicor odata": "API SICOR (Banco Central, OData)",
    "referencias json": "API de localidades e CNAE (IBGE)",
    "referencias ftp": "FTP do DATASUS (tabela SIGTAP)",
    "referencias zip csv": "Zips públicos de códigos (DATASUS e TSE)",
    "siab tabnet": "TabNet do DATASUS (SIAB)",
    "hiperdia tabnet": "TabNet do DATASUS (HIPERDIA)",
    "iarc files": "Arquivos públicos do IARC",
    "saude bucal files": "Levantamentos SB Brasil (Ministério da Saúde)",
    "pnds files": "Bases da PNDS 2006 (Ministério da Saúde)",
    "covitel files": "Microdados do Covitel",
    "cetic files": "Microdados do Cetic.br (NIC.br)",
    "api internacional": "APIs do INE Cabo Verde, OMS, Banco Mundial e ONU",
    "chirps geotiff": "GeoTIFF do CHIRPS (Climate Hazards Center)",
    "era5 zarr": "Zarr do ARCO-ERA5 (Google Cloud)",
    "openaq s3": "Arquivo público do OpenAQ (S3)",
}

CADENCE_PT = {
    "daily": "diária", "weekly": "semanal", "monthly": "mensal",
    "annual": "anual", "irregular": "irregular",
}


# ─── Tradução (en, es) ───
# O que é dado editorial (descrição, nome, grupo, mantenedor, nota de SAME_AS) mora em
# scripts/site_i18n/: catalog.<lang>.json (por chave da fonte) e terms.<lang>.json
# (grupo e mantenedor, por valor em português). O que é rótulo fixo do gerador
# (cadência, modo, selo de volume) é tabela aqui.
I18N_DIR = ROOT / "scripts" / "site_i18n"
LANGS = ("en", "es")

CADENCE_I18N = {
    "en": {"diária": "daily", "semanal": "weekly", "mensal": "monthly",
           "anual": "annual", "irregular": "irregular"},
    "es": {"diária": "diaria", "semanal": "semanal", "mensal": "mensual",
           "anual": "anual", "irregular": "irregular"},
}

# Rótulos de modo traduzidos por valor em português; o que não está aqui
# (siglas e nomes próprios, como "API OpenDataSUS (DEMAS)") fica como está.
MODE_I18N = {
    "en": {
        "FTP DATASUS (microdados)": "DATASUS FTP (microdata)",
        "Crawler gov.br": "gov.br crawler",
        "API ANA HidroWebService": "ANA HidroWebService API",
        "API CETESB QUALAR (ArcGIS)": "CETESB QUALAR API (ArcGIS)",
        "QUALAR CETESB (autenticado)": "CETESB QUALAR (authenticated)",
        "Arquivos abertos ANVISA": "ANVISA open files",
        "Dados abertos MMA (CKAN)": "MMA open data (CKAN)",
        "Arquivo aberto SVSA": "SVSA open file",
        "Dados abertos IBAMA": "IBAMA open data",
        "Arquivos abertos DEMAS": "DEMAS open files",
        "Arquivos do Fundo Nacional de Saúde": "National Health Fund files",
        "API SICONFI (Tesouro)": "SICONFI API (National Treasury)",
        "Microdados IBGE": "IBGE microdata",
        "WFS INPE TerraBrasilis": "INPE TerraBrasilis WFS",
        "TabNet SIOPS (DATASUS)": "SIOPS TabNet (DATASUS)",
        "Arquivos abertos PRF": "PRF open files",
        "Integrador RHC (INCA)": "RHC Integrator (INCA)",
        "Microdados INEP": "INEP microdata",
        "WFS de dados geográficos (SGB e FUNAI)": "Geographic data WFS (SGB and FUNAI)",
        "FTP do Ministério do Trabalho (arquivos 7z)": "Ministry of Labor FTP (7z files)",
        "Dados abertos do MDHC": "MDHC open data",
        "Dados abertos da SENAPPEN": "SENAPPEN open data",
        "Dados abertos do ISP-RJ": "ISP-RJ open data",
        "Dados abertos do Infosiga (Detran-SP)": "Infosiga open data (Detran-SP)",
        "API Transferegov (PostgREST)": "Transferegov API (PostgREST)",
        "API Obrasgov": "Obrasgov API",
        "API IPEADATA (OData)": "IPEADATA API (OData)",
        "TabNet do CVE-SP": "CVE-SP TabNet",
        "ArcGIS REST (Prefeitura do Rio)": "ArcGIS REST (Rio de Janeiro City Hall)",
        "Portal da Transparência (zips mensais da CGU)": "Transparency Portal (monthly CGU zip files)",
        "API Compras.gov.br": "Compras.gov.br API",
        "API do PNCP": "PNCP API",
        "Arquivos do FTP do IBGE": "IBGE FTP files",
        "Planilhas públicas do MapBiomas": "MapBiomas public spreadsheets",
        "Planilhas anuais da SSP-SP": "SSP-SP annual spreadsheets",
        "Portais CKAN de dados abertos": "CKAN open data portals",
        "WebDAV público da Receita Federal": "Federal Revenue Service public WebDAV",
        "API SICOR (Banco Central, OData)": "SICOR API (Central Bank, OData)",
        "API de localidades e CNAE (IBGE)": "IBGE localities and CNAE API",
        "FTP do DATASUS (tabela SIGTAP)": "DATASUS FTP (SIGTAP table)",
        "Zips públicos de códigos (DATASUS e TSE)": "Public code zips (DATASUS and TSE)",
        "TabNet do DATASUS (SIAB)": "DATASUS TabNet (SIAB)",
        "TabNet do DATASUS (HIPERDIA)": "DATASUS TabNet (HIPERDIA)",
        "Arquivos públicos do IARC": "IARC public files",
        "Levantamentos SB Brasil (Ministério da Saúde)": "SB Brasil surveys (Ministry of Health)",
        "Bases da PNDS 2006 (Ministério da Saúde)": "PNDS 2006 data files (Ministry of Health)",
        "Microdados do Covitel": "Covitel microdata",
        "Microdados do Cetic.br (NIC.br)": "Cetic.br microdata (NIC.br)",
        "APIs do INE Cabo Verde, OMS, Banco Mundial e ONU": "INE Cabo Verde, WHO, World Bank and UN APIs",
        "GeoTIFF do CHIRPS (Climate Hazards Center)": "CHIRPS GeoTIFF (Climate Hazards Center)",
        "Zarr do ARCO-ERA5 (Google Cloud)": "ARCO-ERA5 Zarr (Google Cloud)",
        "Arquivo público do OpenAQ (S3)": "OpenAQ public archive (S3)",
        "API IBGE SIDRA": "IBGE SIDRA API",
        "API NASA POWER": "NASA POWER API",
        "API NASA GPM": "NASA GPM API",
        "API NASA FIRMS": "NASA FIRMS API",
        "API INPE Queimadas": "INPE Queimadas API",
    },
    "es": {
        "FTP DATASUS (microdados)": "FTP DATASUS (microdatos)",
        "Crawler gov.br": "Rastreador de gov.br",
        "API ANA HidroWebService": "API ANA HidroWebService",
        "API CETESB QUALAR (ArcGIS)": "API CETESB QUALAR (ArcGIS)",
        "QUALAR CETESB (autenticado)": "QUALAR CETESB (autenticado)",
        "Arquivos abertos ANVISA": "Archivos abiertos de la ANVISA",
        "Dados abertos MMA (CKAN)": "Datos abiertos del MMA (CKAN)",
        "Arquivo aberto SVSA": "Archivo abierto de la SVSA",
        "Dados abertos IBAMA": "Datos abiertos del IBAMA",
        "Arquivos abertos DEMAS": "Archivos abiertos del DEMAS",
        "Arquivos do Fundo Nacional de Saúde": "Archivos del Fondo Nacional de Salud",
        "API SICONFI (Tesouro)": "API SICONFI (Tesoro Nacional)",
        "Microdados IBGE": "Microdatos del IBGE",
        "WFS INPE TerraBrasilis": "WFS INPE TerraBrasilis",
        "TabNet SIOPS (DATASUS)": "TabNet SIOPS (DATASUS)",
        "Arquivos abertos PRF": "Archivos abiertos de la PRF",
        "Integrador RHC (INCA)": "Integrador RHC (INCA)",
        "Microdados INEP": "Microdatos del INEP",
        "WFS de dados geográficos (SGB e FUNAI)": "WFS de datos geográficos (SGB y FUNAI)",
        "FTP do Ministério do Trabalho (arquivos 7z)": "FTP del Ministerio de Trabajo (archivos 7z)",
        "Dados abertos do MDHC": "Datos abiertos del MDHC",
        "Dados abertos da SENAPPEN": "Datos abiertos de la SENAPPEN",
        "Dados abertos do ISP-RJ": "Datos abiertos del ISP-RJ",
        "Dados abertos do Infosiga (Detran-SP)": "Datos abiertos de Infosiga (Detran-SP)",
        "API Transferegov (PostgREST)": "API Transferegov (PostgREST)",
        "API Obrasgov": "API Obrasgov",
        "API IPEADATA (OData)": "API IPEADATA (OData)",
        "TabNet do CVE-SP": "TabNet del CVE-SP",
        "ArcGIS REST (Prefeitura do Rio)": "ArcGIS REST (Alcaldía de Río de Janeiro)",
        "Portal da Transparência (zips mensais da CGU)": "Portal de la Transparencia (zips mensuales de la CGU)",
        "API Compras.gov.br": "API Compras.gov.br",
        "API do PNCP": "API del PNCP",
        "Arquivos do FTP do IBGE": "Archivos del FTP del IBGE",
        "Planilhas públicas do MapBiomas": "Hojas de cálculo públicas de MapBiomas",
        "Planilhas anuais da SSP-SP": "Hojas de cálculo anuales de la SSP-SP",
        "Portais CKAN de dados abertos": "Portales CKAN de datos abiertos",
        "WebDAV público da Receita Federal": "WebDAV público de la Receita Federal",
        "API SICOR (Banco Central, OData)": "API SICOR (Banco Central, OData)",
        "API de localidades e CNAE (IBGE)": "API de localidades y CNAE (IBGE)",
        "FTP do DATASUS (tabela SIGTAP)": "FTP del DATASUS (tabla SIGTAP)",
        "Zips públicos de códigos (DATASUS e TSE)": "Zips públicos de códigos (DATASUS y TSE)",
        "TabNet do DATASUS (SIAB)": "TabNet del DATASUS (SIAB)",
        "TabNet do DATASUS (HIPERDIA)": "TabNet del DATASUS (HIPERDIA)",
        "Arquivos públicos do IARC": "Archivos públicos del IARC",
        "Levantamentos SB Brasil (Ministério da Saúde)": "Encuestas SB Brasil (Ministerio de Salud)",
        "Bases da PNDS 2006 (Ministério da Saúde)": "Bases de la PNDS 2006 (Ministerio de Salud)",
        "Microdados do Covitel": "Microdatos de Covitel",
        "Microdados do Cetic.br (NIC.br)": "Microdatos de Cetic.br (NIC.br)",
        "APIs do INE Cabo Verde, OMS, Banco Mundial e ONU": "APIs del INE Cabo Verde, OMS, Banco Mundial y ONU",
        "GeoTIFF do CHIRPS (Climate Hazards Center)": "GeoTIFF de CHIRPS (Climate Hazards Center)",
        "Zarr do ARCO-ERA5 (Google Cloud)": "Zarr de ARCO-ERA5 (Google Cloud)",
        "Arquivo público do OpenAQ (S3)": "Archivo público de OpenAQ (S3)",
        "API IBGE SIDRA": "API IBGE SIDRA",
        "API NASA POWER": "API NASA POWER",
        "API NASA GPM": "API NASA GPM",
        "API NASA FIRMS": "API NASA FIRMS",
        "API INPE Queimadas": "API INPE Queimadas",
    },
}

# Partes do selo de volume. "pelo menos" usa ≥ e as demais medições usam ≈.
VOLUME_I18N = {
    "pt": {"demand": "volume: sob demanda", "full": "histórico completo", "csv": "em CSV", "dec": ","},
    "en": {"demand": "volume: on demand", "full": "full history", "csv": "as CSV", "dec": "."},
    "es": {"demand": "volumen: bajo demanda", "full": "historial completo", "csv": "en CSV", "dec": ","},
}

# Textos do JSON-LD DataCatalog e da descrição de cada Dataset, por idioma.
DOCS_I18N = {
    "pt": {
        "tag": "pt-BR", "path": "docs.html",
        "name": "Catálogo de bases do Guaraci",
        "desc": "Bases de dados públicos brasileiros (saúde, população, clima, saneamento "
                "e território) que o Guaraci obtém direto das fontes oficiais.",
        "keywords": ["dados públicos", "Brasil"],
        "line": "{d}. Mantenedor: {m}. Atualização {cad}{since}. O Guaraci baixa direto da fonte oficial, por {mode}.",
        "since": ", com dados desde {y}",
    },
    "en": {
        "tag": "en", "path": "en/docs.html",
        "name": "Guaraci data catalog",
        "desc": "Brazilian public datasets (health, population, climate, sanitation "
                "and territory) that Guaraci obtains directly from the official sources.",
        "keywords": ["public data", "Brazil"],
        "line": "{d}. Maintainer: {m}. Update frequency: {cad}{since}. Guaraci downloads directly from the official source, via {mode}.",
        "since": ", with data since {y}",
    },
    "es": {
        "tag": "es", "path": "es/docs.html",
        "name": "Catálogo de bases de datos de Guaraci",
        "desc": "Bases de datos públicas de Brasil (salud, población, clima, saneamiento "
                "y territorio) que Guaraci obtiene directamente de las fuentes oficiales.",
        "keywords": ["datos públicos", "Brasil"],
        "line": "{d}. Mantenedor: {m}. Frecuencia de actualización: {cad}{since}. Guaraci descarga directamente de la fuente oficial, mediante {mode}.",
        "since": ", con datos desde {y}",
    },
}


def volume_label(est: dict | None, lang: str = "pt") -> str | None:
    """Texto do selo de volume; None quando a fonte não tem medição."""
    if not est:
        return None
    t = VOLUME_I18N[lang]
    if est.get("method") == "sob demanda":
        return t["demand"]
    size = est.get("csv_bytes")
    if not size:
        return None
    for unit, div in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if size >= div:
            break
    else:
        unit, div = "KB", 1e3
    num = size / div
    txt = f"{num:.0f}" if num >= 10 else f"{num:.1f}".replace(".", t["dec"])
    prefix = "≥" if est.get("method") == "pelo menos" else "≈"
    return f"{t['full']} {prefix} {txt} {unit} {t['csv']}"


def cli_example(key: str, params: list) -> str:
    names = {p["name"] for p in params}
    parts = [f"guaraci fetch run {key}"]
    if "start_year" in names:
        parts.append("--set start_year=2024 --set end_year=2024")
    if "states" in names:
        parts.append("--set states=SP")
    if "groups" in names:
        for p in params:
            if p["name"] == "groups" and p.get("allowed_values"):
                parts.append(f"--set groups={p['allowed_values'][0]}")
                break
    if "diseases" in names:
        parts.append("--set diseases=DENG")
    if "nu_ano" in names:
        parts.append("--set nu_ano=2024")
    if "latitude" in names:
        parts.append("--set latitude=-23.55 --set longitude=-46.63")
    if "start_date" in names and "start_year" not in names:
        parts.append("--set start_date=2024-01-01 --set end_date=2024-03-31")
    if "station_ids" in names:
        parts.append("--set station_ids=12345678")
    if "variable" in names and "latitude" not in names:
        for p in params:
            if p["name"] == "variable" and p.get("allowed_values"):
                parts.append(f"--set variable={p['allowed_values'][0]}")
                break
    parts.append("--format csv")
    return " ".join(parts)


def main() -> None:
    live = "--live" in sys.argv
    refresh = parse_refresh(sys.argv[1:])
    if refresh:
        live = True

    from guaraci.services.downloads import DownloadService
    from guaraci.orchestrator.cadence import profile_for
    from guaraci.services.same_as import SAME_AS

    service = DownloadService()
    fields_by_source = json.loads(DICT.read_text(encoding="utf-8"))
    stats = json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    volumes = json.loads(VOLUME.read_text(encoding="utf-8"))

    if live:
        stats = run_live_discover(service, stats, refresh)

    descriptors = {d.source: d for d in service.list_sources()}
    missing = [k for k in descriptors if k not in CURATED]

    catalog = {}
    # itera na ordem do CURATED — é a ordem editorial de exibição no site
    for key, cur in CURATED.items():
        desc = descriptors.get(key)
        if desc is None:
            continue
        n, d, g, m, area = cur
        schema = service.get_source_schema(key)
        prof = profile_for(key, desc.mode)
        entry_fields = fields_by_source.get(key, {})
        params = [
            {
                "name": p["name"], "type": p["type"], "desc": p["description"],
                "phase": p["phase"], "required": p["required"], "default": p["default"],
                "allowed": p["allowed_values"], "min": p["minimum"], "max": p["maximum"],
            }
            for p in schema["params"]
        ]
        catalog[key] = {
            "key": key, "n": n, "d": d, "g": g, "m": m, "area": area,
            "mode": desc.mode, "modeLabel": MODE_LABEL.get(desc.mode, desc.mode),
            "cadence": CADENCE_PT.get(prof.cadence.value, prof.cadence.value),
            "minYear": prof.min_year,
            "params": params,
            "fields": entry_fields.get("fields") or [],
            "rowsSampled": entry_fields.get("rows_sampled"),
            "fieldStatus": entry_fields.get("status"),
            "cli": cli_example(key, params),
            "discover": stats.get(key),
        }
        label = volume_label(volumes.get(key))
        if label:
            catalog[key]["volume"] = label
        if key in SAME_AS:
            canon, note = SAME_AS[key]
            catalog[key]["sameAs"] = canon
            catalog[key]["sameAsNote"] = note

    if missing:
        raise SystemExit(f"fontes sem entrada CURATED: {missing}")
    bad = {k: c for k, (c, _) in SAME_AS.items() if k not in catalog or c not in catalog}
    if bad:
        raise SystemExit(f"SAME_AS aponta para fonte inexistente: {bad}")
    extra = set(CURATED) - set(catalog)
    if extra:
        raise SystemExit(f"entradas CURATED sem fonte no serviço: {sorted(extra)}")

    # Falha antes de escrever qualquer arquivo: fonte nova não entra sem tradução.
    i18n = build_i18n(catalog, volumes)

    payload = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text(
        "// GERADO por scripts/build_site_catalog.py — não editar à mão.\n"
        f"// Catálogo detalhado das {len(catalog)} fontes: parâmetros (DownloadService),\n"
        "// campos amostrados (field_dictionary.json), cadência (orquestrador) e discover FTP.\n"
        f"const GUARACI_CATALOG = {payload};\n"
        "const GUARACI_BASES = Object.values(GUARACI_CATALOG);\n"
        f"const GUARACI_DISTINCT = {len(catalog) - len(SAME_AS)};\n",
        encoding="utf-8",
    )
    for lang, data in i18n.items():
        path = write_i18n_js(lang, data)
        print(f"ok: {len(data)} entradas traduzidas ({lang}) -> {path.name}")
    jsonld = write_docs_jsonld(catalog, i18n)
    n_jsonld = jsonld["pt"]
    n_fields = sum(1 for c in catalog.values() if c["fields"])
    n_disc = sum(1 for c in catalog.values() if c["discover"])
    print(f"ok: {len(catalog)} fontes ({len(catalog) - len(SAME_AS)} distintas) -> {OUT}")
    n_vol = sum(1 for c in catalog.values() if c.get("volume"))
    print(f"    {n_fields} com campos amostrados, {n_disc} com discover ao vivo, {n_vol} com selo de volume")
    print(f"    {n_jsonld} bases na marcação DataCatalog de {DOCS.name}")
    for lang in LANGS:
        n = jsonld[lang]
        where = f"{lang}/docs.html"
        print(f"    {n} bases na marcação DataCatalog de {where}" if n is not None
              else f"    {where} ainda não existe: JSON-LD de {lang} pulado")


DOCS = ROOT / "site" / "docs.html"
SITE_URL = "https://sabiadatalake.com.br/guaraci/"
JSONLD_START = "<!-- jsonld:catalogo:inicio (gerado por scripts/build_site_catalog.py) -->"
JSONLD_END = "<!-- jsonld:catalogo:fim -->"
DASHES = "\u2013\u2014"


def load_i18n(lang: str) -> tuple[dict, dict]:
    """Lê catalog.<lang>.json (por chave da fonte) e terms.<lang>.json (grupo e mantenedor)."""
    entries = json.loads((I18N_DIR / f"catalog.{lang}.json").read_text(encoding="utf-8"))
    terms = json.loads((I18N_DIR / f"terms.{lang}.json").read_text(encoding="utf-8"))
    return entries, terms


def build_i18n(catalog: dict, volumes: dict) -> dict:
    """Monta, por idioma, os campos traduzidos de cada entrada do catálogo.

    Campo ausente no resultado significa "use o português" (o nome, quando é sigla
    ou nome próprio). A descrição, o grupo, o mantenedor e a nota de SAME_AS são
    obrigatórios: se faltar algum, ou se sobrar chave que não existe mais, o
    gerador falha listando as chaves, e fonte nova não entra sem tradução.
    """
    out: dict = {}
    problems: list[str] = []
    for lang in LANGS:
        entries, terms = load_i18n(lang)
        miss_d = [k for k in catalog if not (entries.get(k) or {}).get("d")]
        if miss_d:
            problems.append(f"sem descrição traduzida ({lang}): {miss_d}")
        stale = sorted(set(entries) - set(catalog))
        if stale:
            problems.append(f"chaves de tradução sem fonte no catálogo ({lang}): {stale}")
        miss_note = [k for k, c in catalog.items()
                     if c.get("sameAsNote") and not (entries.get(k) or {}).get("sameAsNote")]
        if miss_note:
            problems.append(f"sem nota de SAME_AS traduzida ({lang}): {miss_note}")
        miss_g = sorted({c["g"] for c in catalog.values() if c["g"] not in terms["groups"]})
        miss_m = sorted({c["m"] for c in catalog.values() if c["m"] not in terms["maintainers"]})
        if miss_g:
            problems.append(f"grupos sem tradução ({lang}): {miss_g}")
        if miss_m:
            problems.append(f"mantenedores sem tradução ({lang}): {miss_m}")
        if miss_d or miss_note or miss_g or miss_m:
            continue
        data = {}
        for key, c in catalog.items():
            e = entries[key]
            t = {}
            if e.get("n"):
                t["n"] = e["n"]
            t["d"] = e["d"]
            t["g"] = terms["groups"][c["g"]]
            t["m"] = terms["maintainers"][c["m"]]
            if c.get("sameAsNote"):
                t["sameAsNote"] = e["sameAsNote"]
            if c.get("volume"):
                t["volume"] = volume_label(volumes.get(key), lang)
            t["modeLabel"] = MODE_I18N[lang].get(c["modeLabel"], c["modeLabel"])
            t["cadence"] = CADENCE_I18N[lang].get(c["cadence"], c["cadence"])
            data[key] = t
        with_dash = [k for k, t in data.items()
                     if any(ch in v for v in t.values() for ch in DASHES)]
        if with_dash:
            problems.append(f"travessão ou traço em texto traduzido ({lang}): {with_dash}")
        out[lang] = data
    if problems:
        raise SystemExit("tradução do catálogo incompleta:\n  " + "\n  ".join(problems))
    return out


def write_i18n_js(lang: str, data: dict) -> Path:
    path = ROOT / "site" / "assets" / f"catalog-i18n.{lang}.js"
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path.write_text(
        f"// GERADO por scripts/build_site_catalog.py ({lang}), não editar à mão.\n"
        f"const GUARACI_I18N = {payload};\n",
        encoding="utf-8",
    )
    return path


def write_docs_jsonld(catalog: dict, i18n: dict) -> dict:
    """Escreve a marcação schema.org DataCatalog das bases distintas nos docs.html.

    É o que o Google Dataset Search lê. Um bloco por idioma: site/docs.html (pt-BR),
    site/en/docs.html e site/es/docs.html. As páginas en/ e es/ podem ainda não
    existir (vêm de outra frente): nesse caso o idioma é pulado e o retorno
    traz None para ele. As entradas de SAME_AS ficam de fora, porque repetiriam
    a mesma base. O id da âncora segue o slug() de docs.js.
    """
    import re

    def plain(s: str) -> str:
        # O texto editorial usa travessão como aposto e traço em intervalo de anos;
        # no que vai para o buscador, viram vírgula e hífen.
        s = re.sub(r"(\d)\u2013(\d)", r"\1-\2", s)
        return re.sub(r"\s*[\u2013\u2014]\s*", ", ", s)

    counts: dict = {}
    for lang in ("pt", *LANGS):
        t = DOCS_I18N[lang]
        page = ROOT / "site" / t["path"]
        if not page.exists():
            counts[lang] = None
            continue
        datasets = []
        for key, c0 in catalog.items():
            if c0.get("sameAs"):
                continue
            c = {**c0, **i18n[lang][key]} if lang != "pt" else c0
            n, d, creator = plain(c["n"]), plain(c["d"]), plain(c["m"])
            since = t["since"].format(y=c["minYear"]) if c["minYear"] else ""
            desc = t["line"].format(d=d, m=creator, cad=c["cadence"], since=since, mode=c["modeLabel"])
            if len(desc) < 50:
                raise SystemExit(f"descrição curta demais no JSON-LD ({lang}, {key}): {desc!r}")
            ds = {
                "@type": "Dataset",
                "name": f"{n}: {d}",
                "description": desc,
                "url": SITE_URL + t["path"] + "#src-" + re.sub(r"[^a-z0-9]+", "-", key, flags=re.I).strip("-"),
                "creator": {"@type": "Organization", "name": creator},
                "keywords": [plain(c["g"]), *t["keywords"]],
                "isAccessibleForFree": True,
                "inLanguage": t["tag"],
            }
            if c["minYear"]:
                ds["temporalCoverage"] = f"{c['minYear']}/.."
            datasets.append(ds)

        doc = {
            "@context": "https://schema.org",
            "@type": "DataCatalog",
            "name": t["name"],
            "description": t["desc"],
            "url": SITE_URL + t["path"],
            "inLanguage": t["tag"],
            "publisher": {"@type": "Organization", "name": "AutoAI-Pandemics (ICMC-USP)",
                          "url": "https://autoaipandemics.icmc.usp.br/"},
            "dataset": datasets,
        }
        body = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        html = page.read_text(encoding="utf-8")
        i, j = html.find(JSONLD_START), html.find(JSONLD_END)
        if i < 0 or j < i:
            raise SystemExit(f"marcadores do JSON-LD não encontrados em {page}")
        block = f'{JSONLD_START}\n  <script type="application/ld+json">{body}</script>\n  '
        page.write_text(html[:i] + block + html[j:], encoding="utf-8", newline="")
        counts[lang] = len(datasets)
    if counts["pt"] is None:
        raise SystemExit(f"{DOCS} não existe")
    return counts


# Anos candidatos por fonte (fontes legadas não têm dados recentes). O default
# desce a partir do ano corrente: sem isso a lista envelhecia e o ano mais novo
# nunca chegava a ser testado.
DEFAULT_YEARS = [datetime.date.today().year - i for i in range(4)]

YEAR_CANDIDATES = {
    "cih": [2010],
    "pni": [2021, 2019, 2015],
    "sinasc": [2022, 2021],
    "siscan": [2015],
    "sisprenatal": [2013],
    "default": DEFAULT_YEARS,
}


def _all_groups(service, key: str):
    for p in service.get_source_schema(key)["params"]:
        if p["name"] == "groups" and p.get("allowed_values"):
            return list(p["allowed_values"])
    return None


def parse_refresh(argv: list[str]) -> frozenset[str]:
    """`--refresh` revalida todas as fontes FTP; `--refresh=a,b` só as citadas."""
    keys: set[str] = set()
    for arg in argv:
        if arg == "--refresh":
            keys.add("*")
        elif arg.startswith("--refresh="):
            keys.update(k.strip() for k in arg.split("=", 1)[1].split(",") if k.strip())
    return frozenset(keys)


def run_live_discover(service, stats: dict, refresh: frozenset[str] = frozenset()) -> dict:
    """Discover ao vivo (contagem de arquivos, sem download) nas fontes FTP."""
    ftp_sources = [
        d.source for d in service.list_sources()
        if d.mode in ("datasus ftp", "pysus ftp")
    ]
    for key in ftp_sources:
        stale = "*" in refresh or key in refresh
        if stale:
            stats.pop(key, None)
        elif stats.get(key, {}).get("files"):
            print(f"cache: {key}")
            continue
        for year in YEAR_CANDIDATES.get(key, YEAR_CANDIDATES["default"]):
            try:
                if key in ("sim", "sinan"):
                    summary = _discover_sim_sinan(key, year)
                else:
                    kwargs = {"start_year": year, "end_year": year}
                    groups = _all_groups(service, key)
                    if groups:
                        kwargs["groups"] = groups
                    result = service.discover(key, **kwargs)
                    summary = {
                        "year": year,
                        "files": result.get("documents_found", 0),
                        "byGroup": result.get("by_group") or None,
                    }
            except Exception as exc:  # noqa: BLE001 — preflight best-effort
                print(f"skip: {key}@{year} ({type(exc).__name__}: {exc})")
                continue
            if summary["files"]:
                stats[key] = {k: v for k, v in summary.items() if v}
                print(f"live: {key}@{year} -> {summary['files']} arquivos")
                break
            print(f"vazio: {key}@{year}")
    STATS.parent.mkdir(exist_ok=True)
    STATS.write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    return stats


def _discover_sim_sinan(key: str, year: int) -> dict:
    """SIM/SINAN não passam pelo service.discover — usa o módulo FTP direto."""
    import asyncio

    from guaraci.datasus.ftp.client import DatasusFtpClient
    from guaraci.datasus.ftp.discovery import discover_sim, discover_sinan

    async def _run():
        async with DatasusFtpClient() as client:
            if key == "sim":
                return await discover_sim(client, years=[year])
            return await discover_sinan(client, years=[year])

    records = asyncio.run(_run())
    by_group: dict[str, int] = {}
    for rec in records:
        by_group[rec.group] = by_group.get(rec.group, 0) + 1
    return {"year": year, "files": len(records), "byGroup": by_group or None}


if __name__ == "__main__":
    main()
