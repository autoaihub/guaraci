# Espelho dos dados no servidor hospedado (plano)

Este documento é só plano: não há código de servidor nele nem no restante da branch. Hoje, toda coleta do modo hospedado vai à origem no momento do pedido. Por isso uma base cujo servidor está fora do ar, ou cuja porta de saída está fechada (o FTP 21 do DATASUS), fica indisponível justamente quando alguém a quer. O espelho é uma cópia local, mantida pelo orquestrador, da qual a interface passa a servir o arquivo sem ir à origem.

Todos os números abaixo saem de `guaraci/data/volume_estimates.json` (tamanho do CSV da série inteira, em bytes decimais, medido ou estimado em 2026-10-15), do perfil de cada fonte em `guaraci/orchestrator/cadence.py` e do mapa de servidores FTP em `guaraci/services/origins.py`. A conta foi feita sobre as 382 fontes que o `DownloadService` lista nesta base: 289 têm tamanho no arquivo, e 93 não têm (87 delas por HTTPS e 6 por FTP). Os 8,89 TB somados são só das que têm tamanho, e portanto um piso.

## O que cabe em 100 GB

| Grupo | Fontes | Com tamanho | Soma |
|---|---|---|---|
| HTTPS, menos de 1 GB cada | 212 | 212 | 26,14 GB |
| HTTPS, de 1 a 5 GB | 27 | 27 | 54,51 GB |
| HTTPS, 5 GB ou mais, ou sem tamanho | 114 | 27 | 2.532 GB nas 27 medidas (só `inss_beneficios_cessados` tem 1.194 GB); as 87 sem tamanho ficam de fora da conta |
| FTP, menos de 5 GB | 19 | 13 | 11,11 GB |
| FTP, `sinan`, `sinasc`, `sim` | 3 | 3 | 69,43 GB (19,51, 24,13 e 25,79) |
| FTP, `pni`, `sih`, `cnes`, `sia`, `ciha`, `siscan` e `siscan_csv` | 7 | 7 | 6.199 GB (`sia` sozinha tem 4.806 GB) |

Os 100 GB prometidos não são todos do espelho. Sobram menos pelas seguintes reservas, que são premissas deste plano e precisam de confirmação no servidor: 5 GB livres mínimos, que o próprio serviço exige antes de aceitar coleta (`min_free_disk_bytes` em `guaraci/hosted/settings.py`); cerca de 15 GB para as saídas das coletas, já que cada uma pode chegar a 2 GB (`max_job_bytes`) e fica 48 horas no disco; e cerca de 5 GB de ambiente Python, banco e logs. Restam então uns 75 GB. Com os 46 GB de disco de hoje, a mesma conta deixa uns 21 GB, que não cobrem nem o primeiro grupo da tabela.

Os tamanhos são de CSV puro. Se o espelho guardar a árvore em gzip, o espaço cai, mas não há medida de taxa de compressão no repositório, e isso precisa ser medido em três ou quatro bases antes de se contar com ele. Pelo mesmo motivo, o espelho deve usar só a camada `raw` do orquestrador (`--tier raw`): o padrão é `both`, e a camada `refined` repete as mesmas linhas reparticionadas (`docs/ORCHESTRATOR.md`), o que dobraria o consumo das bases do DATASUS.

### Ordem de entrada

1. **Fase 1: HTTPS abaixo de 1 GB.** São 212 bases, com 26,14 GB, ou 35% de 75 GB. Pesam pouco e são as mais baratas de manter, e já funcionam hoje sem depender da porta 21. Quatorze delas estão fora da varredura automática (`auto=False` no perfil: o grupo `inep_*` e `mdhc_ligue180`, por exemplo) e precisam de uma lista explícita para entrar, porque o orquestrador as ignora.
2. **Fase 2: HTTPS de 1 a 5 GB, por uso.** Somam 54,51 GB, e juntas com a fase 1 chegam a 80,65 GB, acima do que sobra. Entram as mais pedidas até o espaço acabar. O ranking de uso não está no repositório: ele mora no banco do servidor (o painel de administração mostra "fontes mais pedidas", a partir dos eventos `job_create`), e a primeira tarefa da fase é exportá-lo. Sem esse ranking, a escolha seria um palpite.
3. **Fase 3: FTP, só depois da porta 21 (ou de um preenchimento por fora, ver abaixo).** Primeiro as 19 bases pequenas (11,11 GB: `sigtap_tabela_unificada`, `pni_cobertura_vacinal_residencia`, `cih`, `painel_oncologia`, `sisprenatal`, `resp`, `pce`, o CAGED e a RAIS pequenos), depois `sim` (25,79 GB) e `sinasc` (24,13 GB). Fases 1 e 3 pequenas e `sim` somam 63,04 GB, dentro dos 75 GB, e deixam 12 GB para a fase 2. O `sinan` (19,51 GB) só entra se sobrar espaço.
4. **Fora do espelho.** `pni` (131,8 GB), `sih` (560 GB), `cnes` (596 GB), `sia` (4.806 GB) e as 27 bases HTTPS medidas com 5 GB ou mais: não cabem em 100 GB. `ciha`, `siscan` e `siscan_csv` (de 17 a 53 GB) só entrariam com espaço sobrando, e as 87 HTTPS sem tamanho precisam ser medidas antes de qualquer decisão. Elas seguem indo à origem, com os limites de 2 GB e 120 minutos por coleta que já existem. Para as fontes particionadas por ano e UF (as do DATASUS), um espelho parcial dos anos recentes é possível, mas é desenho à parte, e este plano não o cobre.

## Como o orquestrador manteria o espelho

O orquestrador já tem o que o espelho precisa: uma árvore de arquivos por fonte, grupo, UF, ano e mês (`guaraci/orchestrator/paths.py`) e um `_ledger.csv` que só cresce, em que cada linha traz data, situação, tamanho na origem (`src_size`) e caminho do arquivo. O planejamento do `update` repuxa o que o ledger não tem ou o que mudou de tamanho na origem (`Ledger.satisfied` em `guaraci/orchestrator/ledger.py`), e é isso que mantém fresco o arquivo do ano corrente que cresce.

O que muda é só onde roda e o que entra:

- **Um processo à parte, fora do serviço.** O serviço sobe com um único worker do uvicorn, num servidor de 2 vCPU e 3,8 GB de RAM. A atualização deve rodar por cron, com `scripts/server/orchestrate.sh` (que já tem trava contra execução dupla e grava em `<raiz>/_logs/`), de madrugada, com `GUARACI_BRONZE_ROOT` apontando para a pasta do espelho e `-s` com a lista de fontes de cada fase. O consumo de memória de uma decodificação de arquivo do DATASUS dentro do orquestrador não foi medido aqui, e deve ser antes de ligar a fase 3.
- **Ritmo pela cadência.** Hoje o `update` olha todas as fontes selecionadas a cada execução, e a cadência do perfil só decide o nome do instantâneo diário (`planner.py`). Dentre as 239 bases HTTPS das fases 1 e 2, 79 publicam por semana, 63 por mês, 70 por ano, 23 sem regularidade e 4 por dia (contagem sobre as de menos de 5 GB). O plano é dividir a lista em três crons: diário para as de cadência diária e semanal, semanal para as mensais e mensal para as anuais e irregulares. Isso exige uma pequena mudança no orquestrador (um filtro por cadência), que fica para a implementação.
- **Instantâneos com retenção.** As fontes do tipo `snapshot` guardam uma cópia datada por execução e nunca apagam (`docs/ORCHESTRATOR.md`). As três bases diárias da fase 1 (`ses_go_mapa_leitos`, `ses_go_mortalidade`, `ses_go_regulacao_indicadores`) pesam 36,5, 58,3 e 5,7 MB, perto de 100 MB por dia, ou uns 37 GB por ano se todas as cópias ficarem. O espelho precisa manter só as últimas N cópias (sete bastam para o uso descrito aqui), e o código dessa retenção ainda não existe.
- **Volume conferido.** O próprio `src_size` do ledger vira o volume exato que a estimativa mostra ao usuário, no lugar do número estimado.

## Como a interface serviria o espelho

A coleta hospedada continua sendo um job com pasta de saída própria, link assinado e prazo de 48 horas. Só muda o que o job faz por dentro:

1. Antes de enfileirar e na estimativa, o servidor pergunta a um módulo novo de espelho se o pedido (fonte, anos, UF) cai em partições que o ledger tem como `ok` e dentro do prazo de frescor. Sugestão de prazo por cadência: 2 dias para diária, 10 para semanal, 40 para mensal, 400 para anual e 120 para irregular.
2. Se cai, o job vira uma cópia: junta os arquivos das partições na pasta de saída do usuário, sem tocar na origem. Não pode ser link simbólico, porque `list_files` em `guaraci/hosted/artifacts.py` ignora link simbólico de propósito (impede travessia de pasta). Vale link duro, se espelho e saídas ficarem no mesmo volume, e cópia, se não ficarem; em ambos os casos o custo de disco passageiro fica abaixo do teto de 2 GB por coleta.
3. Se o pedido é mais fino que a partição (um intervalo de datas dentro do ano, um município), a primeira versão não tenta filtrar: segue à origem como hoje. Filtrar o CSV em fluxo dentro do espelho é possível, mas gasta CPU e entra nos 120 minutos de teto, e fica como segunda etapa.
4. A regra de escolha entre espelho e origem é: base com origem alcançável e espelho vencido vai à origem; base com origem inalcançável (FTP fechado) e espelho existente é servida do espelho, com aviso na tela de que a cópia é de tal data. É nesse segundo caso que o espelho tira bases hoje "Indisponíveis agora" da lista de bloqueadas.

O ponto de ligação com a interface é o mesmo que a sonda de origens usa (`guaraci/hosted/availability.py`, mantida por outra frente e por isso não tocada aqui): a disponibilidade de uma base passa a ser "origem alcançável ou espelho fresco". O módulo de espelho só precisa expor uma consulta barata, sem varrer disco, que devolva as partições, a data e o tamanho a partir do ledger.

## O que depende do FTP 21 e o que depende de disco

| Depende de | O que fica travado | Como destravar |
|---|---|---|
| Saída FTP 21 e portas passivas liberadas (pedido à infraestrutura) | As 29 bases do DATASUS, do SIGTAP e do MTE por FTP, entre elas `sim`, `sinasc`, `sinan` e as 19 pequenas. O orquestrador também precisa do FTP para listar e comparar o tamanho na origem. | Liberar a porta. Alternativa sem a liberação: rodar o orquestrador numa máquina que alcance o FTP e enviar a árvore ao servidor por `rsync` pela porta SSH. A árvore é só arquivos mais o `_ledger.csv`, mas a fusão do ledger vindo de fora não foi testada, e a atualização ficaria manual ou presa a outra máquina. |
| Disco de 100 GB de fato (hoje são 46 GB) | Tudo além de uma parte da fase 1, e `sim`, `sinasc` e a fase 2 por inteiro. | Confirmar o volume com a infraestrutura. Com 46 GB, entra só a fase 1 parcial, as menores primeiro (154 bases abaixo de 0,1 GB somam 2,82 GB). |
| Espelho e saídas no mesmo volume | Link duro ao servir. Sem isso, a cópia dobra o uso por 48 horas, dentro da reserva de 15 GB. | Montar as duas pastas no mesmo sistema de arquivos. |

A fase 1 é a única que não depende de nenhum dos dois pedidos além do disco, e por isso é o primeiro passo de qualquer cenário.

## O que este plano não verificou

- O ranking de uso real das fontes, que está no banco do servidor.
- A taxa de compressão do CSV e a memória do orquestrador ao decodificar arquivo do DATASUS.
- Se os tamanhos dos três instantâneos diários valem por cópia.
- A reserva de 15 GB para saídas e de 5 GB para o ambiente, que são premissas.
- Se o `rsync` pela porta SSH do servidor está liberado para a conta `sabia`.
