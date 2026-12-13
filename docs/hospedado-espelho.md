# Espelho dos dados no servidor hospedado

O espelho é uma cópia local dos dados, guardada no servidor hospedado, da qual a interface serve o arquivo sem ir à origem. Este documento tem duas partes: a primeira descreve a versão que já existe, restrita a quatro bases de câncer, e a segunda mantém o plano para as demais bases, que continua sem código.

## Versão implementada: bases de câncer do FTP do DATASUS

O servidor hospedado ficou sem acesso ao FTP do DATASUS até 11/12/2026, porque a saída pela porta 21 estava fechada, e nesse período `siscan_csv`, `siscan`, `painel_oncologia` e `sim` apareciam como "Indisponíveis agora". O espelho cobre essa situação se ela voltar. Com `GUARACI_MIRROR_ROOT` apontando para uma pasta, o servidor passa a guardar uma cópia em Parquet (zstd) dessas quatro bases, e a disponibilidade de cada uma vira "origem alcançável ou cópia presente". A regra de escolha é simples. Com a origem respondendo, a coleta vai ao FTP como sempre; quando a sonda da porta 21 marca a origem como fora, a estimativa e a coleta saem da cópia, e o job traz o aviso "cópia de dd/mm/aaaa".

Estado em 2026-12-10: o código está só no working tree da branch, o espelho completo está montado no notebook (6,46 GB) e o envio e o deploy esperam a VPN, que só o Luis liga.

### Árvore e índice

A pasta do espelho é estável e documentada, porque outros projetos leem os mesmos arquivos brutos (o Bem-te-vi, por exemplo). Cada arquivo é um Parquet com compressão zstd, no caminho `<fonte>/<grupo>/<ano>/<UF>.parquet`, e o índice `_indice.json` fica na raiz.

| Fonte | Grupo | UF | Conteúdo |
|---|---|---|---|
| `siscan_csv` | a tabela (`MAMOGRAFIA`, `CITO_COLO`, `HISTO_MAMA_PACNT` e as outras sete) | sigla da UF de residência; `XX` se vazia ou desconhecida | O CSV do SISCAN atual, de 2013 ao último ano publicado, com todas as colunas como texto, como no CSV |
| `siscan` | `CC` (colo do útero) ou `CM` (mama) | sigla da UF | SISCOLO e SISMAMA, de 2006 a 2015, com os meses de cada ano juntos |
| `painel_oncologia` | `PO` | `BR` | O consolidado nacional anual do Painel de Oncologia, de 2013 ao último ano publicado |
| `sim` | `CID10` | sigla da UF, e `BR` para o consolidado nacional (DOBR) | Declarações de óbito por UF de residência, de 1996 ao último ano publicado |

O `siscan_csv` não traz o arquivo por UF na origem: cada CSV é de uma tabela e um ano para o país inteiro, e a montagem o divide pela UF de residência. A coluna usada é `SG_UF_RESIDENCIA` quando a tabela a tem e, nas tabelas que só trazem o código (citopatológico de colo), o `CO_UF_RESIDENCIA` convertido pela tabela do IBGE. O DOBR do SIM é a união exata dos arquivos por UF (conferido em 2012, 2013, 2014, 2015 e 2019), e por isso um pedido sem UF usa só o BR, e nunca os dois juntos, que duplicariam cada óbito.

O `_indice.json` lista cada partição com fonte, grupo, ano, UF, caminho, bytes, linhas, tamanho estimado do CSV equivalente, data da cópia e tamanho do arquivo de origem. O servidor lê só esse arquivo, que fica em memória e é relido quando ele muda; a consulta de disponibilidade nunca varre a árvore. A montagem é quem mantém o índice, e o envio o leva por último, de modo que o servidor nunca anuncia uma partição que ainda não chegou inteira.

### O que o pedido pode ser

A partição é a menor unidade servida: fonte, grupo, ano e UF. O pedido normal do formulário cabe nela, porque o `siscan_csv` pede tabelas e anos, o `siscan` e o `sim` pedem grupos, anos e UFs (`states`), e o `painel_oncologia` pede só anos. Filtro mais fino, como município, sexo, causa básica, ano do óbito ou a coluna `uf` do `sim`, não é aplicado sobre a cópia. Enquanto a origem estiver fora, esse pedido recebe 503 com a explicação do que tirar, e quando a origem voltar ele segue ao FTP como sempre. O mesmo vale para SQLite: a cópia entrega CSV e Parquet.

Quando o pedido pede partições que a cópia não tem (um ano que ainda não foi montado, uma UF sem arquivo), a cópia serve o que tem, lista o que faltou nos avisos e a coleta termina como parcial. Se não tiver nenhuma, o pedido é recusado com a lista do que faltou.

### O que sai de uma coleta

Cada coleta devolve um arquivo por grupo e ano, no formato pedido (`SISCAN_MAMOGRAFIA_2023.csv`, `sim_CID10_2022.parquet`, `painel_oncologia_2024.parquet`), mais o `copia_local.json` com as partições usadas, a data da cópia e o que faltou. Para o Parquet de uma partição só, o arquivo é um link duro para o espelho, e se a pasta do espelho e a das saídas estiverem em volumes diferentes, uma cópia; nunca é link simbólico, porque `list_files` em `guaraci/hosted/artifacts.py` ignora link simbólico de propósito. Quando há várias UFs, ou o formato é CSV, o arquivo é gerado em fluxo a partir dos Parquet, sem carregar tudo na memória. Os limites existentes valem como antes: a estimativa recusa o que passa de 2 GB (no CSV, pelo tamanho estimado do CSV equivalente, e no Parquet, pelo tamanho do arquivo), e o corte por tempo é o mesmo.

O aviso "cópia de dd/mm/aaaa" aparece nos `warnings` da estimativa (`POST /sources/{fonte}/discovery`) e nos avisos do job. O campo `mirror` de `GET /sources` (data, anos, grupos, partições e bytes) e a chave `mirror` de `GET /admin/origins` dizem o que o servidor guarda, e `blocked_sources` deixa de listar a base que tem cópia. O selo "cópia de dd/mm/aaaa" no cartão do catálogo ainda não existe, porque o `app.js` estava com outra frente quando isto foi feito: a interface mostra a base como disponível e o aviso aparece na estimativa e no andamento da coleta.

### Montar a cópia (máquina que alcança o FTP)

```bash
python scripts/espelho_montar.py --raiz C:/dados-cancer/espelho --fontes painel_oncologia
python scripts/espelho_montar.py --raiz C:/dados-cancer/espelho --fontes siscan_csv --tabelas MAMOGRAFIA --anos 2023
python scripts/espelho_montar.py --raiz C:/dados-cancer/espelho --fontes siscan --desde 2006 --ate 2015
python scripts/espelho_montar.py --raiz C:/dados-cancer/espelho --fontes sim --desde 2015 --ufs PR,SP
python scripts/espelho_montar.py --raiz C:/dados-cancer/espelho --relatorio
```

O comando é retomável: a partição já gravada com o mesmo tamanho na origem é pulada, e `--forcar` refaz tudo. O FTP do DATASUS entrega cerca de 0,7 MB/s por conexão, mas o total cresce com o número de conexões; por isso a carga completa foi feita com uma dezena de processos em paralelo, cada um com uma fonte, uma tabela ou uma faixa de anos, e o índice é atualizado sob trava. O `siscan_csv` baixa o CSV com retomada (REST), converte em blocos de 32 MB com pyarrow (a memória não depende do tamanho do arquivo) e limita a três as conversões simultâneas entre processos. Uma primeira versão que convertia com polars passou de 15 GB de memória num CSV de 1,7 GB; a troca por leitura em blocos reduziu o pico a cerca de 3 GB por conversão. Os arquivos temporários ficam em `<raiz>/.tmp` e saem ao fim de cada partição.

### Enviar para o servidor (precisa da VPN)

```bash
python scripts/espelho_enviar.py --raiz C:/dados-cancer/espelho --dry-run
python scripts/espelho_enviar.py --raiz C:/dados-cancer/espelho
```

O envio usa só `ssh` (o Windows do notebook não traz rsync): lê o `_indice.json` do servidor, calcula o que falta ou mudou, manda os Parquet em lotes de 2 GB por um fluxo `tar` para `~/guaraci-dados/espelho/.envio`, move cada lote para o lugar e então grava o índice remoto. Uma queda no meio retoma do lote seguinte. O comando para antes de enviar se o disco livre do servidor, depois do envio, ficar abaixo de 20 GB (`--reserva-gb`). A conta e a porta vêm de `GUARACI_SSH` e `GUARACI_SSH_PORT` (padrão `sabia@10.10.20.12` e 9000).

No servidor, a única configuração é a variável do `~/guaraci.env`, e o serviço precisa reiniciar para lê-la:

```
GUARACI_MIRROR_ROOT=/home/sabia/guaraci-dados/espelho
```

Depois de `git pull`, `bash deploy/hospedado/instalar.sh` e `systemctl --user restart guaraci`, conferir em `/admin/origins` (chave `mirror`) e com uma coleta pelo `.claude/orquestracao/testar-coleta.ps1`. O código novo precisa estar na branch implantada: sem ele, a variável é ignorada e as quatro bases seguem indisponíveis.

### Tamanhos medidos

Medidos em 2026-12-10, depois da carga completa, a partir do `_indice.json` (`python scripts/espelho_montar.py --raiz ... --relatorio`). A carga levou cerca de duas horas e quarenta minutos, com a conexão do FTP como gargalo.

| Fonte | Anos | Partições | Linhas | Parquet (zstd) | Origem | CSV equivalente (estimado) |
|---|---|---|---|---|---|---|
| `painel_oncologia` | 2013 a 2026 | 14 | 5,7 milhões | 95 MB | 204 MB em DBC | 676 MB |
| `siscan_csv` | 2013 a 2025, 10 tabelas | 3.414 | 209,4 milhões | 3,39 GB | 53,38 GB em CSV | 41,4 GB |
| `siscan` | 2006 a 2015 | 416 | 82,9 milhões | 783 MB | 2,50 GB em DBC | 20,6 GB |
| `sim` | 1996 a 2026 | 868 | 73,4 milhões | 2,19 GB | 5,18 GB em DBC | 20,0 GB |
| Total | | 4.712 | 371,4 milhões | 6,46 GB | | |

O `siscan_csv` cai de 53,4 GB de CSV para 3,4 GB de Parquet, uma razão de 15,8 vezes, e o `sim` e o `siscan` ficam de 2 a 3 vezes menores que o DBC, que já vem comprimido. Contra o CSV equivalente, o Parquet ocupa de 4% (`siscan`) a 14% (painel). Das quatro bases, 1,11 GB do `sim` são os arquivos `BR` (DOBR), que repetem as UFs; mantê-los custa esse espaço e deixa o pedido sem UF virar um link duro de um arquivo só, e tirá-los é possível se o disco apertar. O maior Parquet de um pedido é o do `siscan_csv` `CITO_COLO_PACNT` de 2023, com 169 MB.

O plano estimava 53 GB para o `siscan_csv`, 25,8 GB para o `sim`, 17,4 GB para o `siscan` e 1,2 GB para o painel, em CSV, e a conta de espaço foi feita sobre esses números. Em Parquet, as quatro bases somam 6,46 GB. Com o disco de 46 GB do servidor e a reserva de 20 GB livres, cabe tudo, inclusive o `sim` completo, e não foi preciso priorizar. O `scripts/espelho_enviar.py` confere o espaço livre de verdade antes de enviar e para se o envio deixasse menos de 20 GB.

### Limites desta versão

- A cópia é uma fotografia: não se atualiza sozinha. Para pegar o ano corrente (o SIM e o painel publicam por ano, o SISCAN CSV por ano e tabela), é preciso rodar a montagem de novo no notebook e reenviar. O índice guarda a data de cada partição e o aviso mostra a mais antiga e a mais nova.
- Só as quatro bases. As demais seguem ao FTP ou à origem HTTP, e o plano para elas está na segunda parte.
- O selo "cópia de dd/mm/aaaa" no catálogo não foi feito, como dito acima.
- Um CSV acima de 2 GB não sai pela interface mesmo com a cópia, porque vale o teto de volume por coleta. Isso atinge o `siscan` do grupo `CC` de 2006 a 2013 com todas as UFs (de 2,2 a 2,6 GB estimados); o mesmo pedido em Parquet (de 80 a 99 MB) cabe, e o CSV cabe por UF. A estimativa do CSV vem de uma amostra das primeiras linhas e, na conferência com `SISCAN_MAMOGRAFIA_2023`, ficou a 0,7% do arquivo gerado (737 MB estimados, 732 MB gerados).
- A cópia não aplica filtro dentro da partição, como descrito acima.
- A montagem exige disco no notebook, porque o `.tmp` guarda os CSV baixados (até 2,2 GB cada) até a conversão acabar.

### O que a origem tem de estranho

Três achados da montagem. A fonte `siscan_csv` ao vivo está configurada para CSV separado por `;`, em UTF-8 ou cp1252, e por isso provavelmente não trata os dois primeiros (não foi testado aqui):

- `SISCAN_CITO_COLO_PACNT_2015.csv` está em UTF-32 (little endian, sem BOM): cada caractere ocupa quatro bytes. A montagem detecta UTF-16 e UTF-32 e converte antes de ler.
- `SISCAN_MAMOGRAFIA_2013.csv` vem separado por vírgula, e não por ponto e vírgula como os outros 129. Lido com `;`, o arquivo inteiro vira uma coluna só. A montagem escolhe o separador pelo cabeçalho.
- `SISCAN_CITO_COLO_*.csv` não traz a sigla da UF, só o código IBGE `CO_UF_RESIDENCIA`, e a linha com o código vazio ou desconhecido vai para a partição `XX`, que existe em 14 tabelas-ano e soma 33 linhas no total.

## Plano geral para as demais bases (sem código)

Fora das quatro bases acima, nada disso existe no código: a coleta do modo hospedado vai à origem no momento do pedido, e a base cujo servidor está fora do ar fica indisponível justamente quando alguém a quer. O texto abaixo é o plano original, escrito antes da versão de câncer. Onde ele fala de `sim`, `siscan`, `siscan_csv`, de FTP e de um espelho parcial dos anos recentes, vale o que está na parte anterior; o restante segue como plano.

Todos os números abaixo saem de `guaraci/data/volume_estimates.json` (tamanho do CSV da série inteira, em bytes decimais, medido ou estimado em 2026-10-15), do perfil de cada fonte em `guaraci/orchestrator/cadence.py` e do mapa de servidores FTP em `guaraci/services/origins.py`. A conta foi feita sobre as 382 fontes que o `DownloadService` lista nesta base: 289 têm tamanho no arquivo, e 93 não têm (87 delas por HTTPS e 6 por FTP). Os 8,89 TB somados são só das que têm tamanho, e portanto um piso.

### O que cabe em 100 GB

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

#### Ordem de entrada

1. **Fase 1: HTTPS abaixo de 1 GB.** São 212 bases, com 26,14 GB, ou 35% de 75 GB. Pesam pouco e são as mais baratas de manter, e já funcionam hoje sem depender da porta 21. Quatorze delas estão fora da varredura automática (`auto=False` no perfil: o grupo `inep_*` e `mdhc_ligue180`, por exemplo) e precisam de uma lista explícita para entrar, porque o orquestrador as ignora.
2. **Fase 2: HTTPS de 1 a 5 GB, por uso.** Somam 54,51 GB, e juntas com a fase 1 chegam a 80,65 GB, acima do que sobra. Entram as mais pedidas até o espaço acabar. O ranking de uso não está no repositório: ele mora no banco do servidor (o painel de administração mostra "fontes mais pedidas", a partir dos eventos `job_create`), e a primeira tarefa da fase é exportá-lo. Sem esse ranking, a escolha seria um palpite.
3. **Fase 3: FTP, só depois da porta 21 (ou de um preenchimento por fora, ver abaixo).** Primeiro as 19 bases pequenas (11,11 GB: `sigtap_tabela_unificada`, `pni_cobertura_vacinal_residencia`, `cih`, `painel_oncologia`, `sisprenatal`, `resp`, `pce`, o CAGED e a RAIS pequenos), depois `sim` (25,79 GB) e `sinasc` (24,13 GB). Fases 1 e 3 pequenas e `sim` somam 63,04 GB, dentro dos 75 GB, e deixam 12 GB para a fase 2. O `sinan` (19,51 GB) só entra se sobrar espaço.
4. **Fora do espelho.** `pni` (131,8 GB), `sih` (560 GB), `cnes` (596 GB), `sia` (4.806 GB) e as 27 bases HTTPS medidas com 5 GB ou mais: não cabem em 100 GB. `ciha`, `siscan` e `siscan_csv` (de 17 a 53 GB) só entrariam com espaço sobrando, e as 87 HTTPS sem tamanho precisam ser medidas antes de qualquer decisão. Elas seguem indo à origem, com os limites de 2 GB e 120 minutos por coleta que já existem. Para as fontes particionadas por ano e UF (as do DATASUS), um espelho parcial dos anos recentes é possível, mas é desenho à parte, e este plano não o cobre.

### Como o orquestrador manteria o espelho

O orquestrador já tem o que o espelho precisa: uma árvore de arquivos por fonte, grupo, UF, ano e mês (`guaraci/orchestrator/paths.py`) e um `_ledger.csv` que só cresce, em que cada linha traz data, situação, tamanho na origem (`src_size`) e caminho do arquivo. O planejamento do `update` repuxa o que o ledger não tem ou o que mudou de tamanho na origem (`Ledger.satisfied` em `guaraci/orchestrator/ledger.py`), e é isso que mantém fresco o arquivo do ano corrente que cresce.

O que muda é só onde roda e o que entra:

- **Um processo à parte, fora do serviço.** O serviço sobe com um único worker do uvicorn, num servidor de 2 vCPU e 3,8 GB de RAM. A atualização deve rodar por cron, com `scripts/server/orchestrate.sh` (que já tem trava contra execução dupla e grava em `<raiz>/_logs/`), de madrugada, com `GUARACI_BRONZE_ROOT` apontando para a pasta do espelho e `-s` com a lista de fontes de cada fase. O consumo de memória de uma decodificação de arquivo do DATASUS dentro do orquestrador não foi medido aqui, e deve ser antes de ligar a fase 3.
- **Ritmo pela cadência.** Hoje o `update` olha todas as fontes selecionadas a cada execução, e a cadência do perfil só decide o nome do instantâneo diário (`planner.py`). Dentre as 239 bases HTTPS das fases 1 e 2, 79 publicam por semana, 63 por mês, 70 por ano, 23 sem regularidade e 4 por dia (contagem sobre as de menos de 5 GB). O plano é dividir a lista em três crons: diário para as de cadência diária e semanal, semanal para as mensais e mensal para as anuais e irregulares. Isso exige uma pequena mudança no orquestrador (um filtro por cadência), que fica para a implementação.
- **Instantâneos com retenção.** As fontes do tipo `snapshot` guardam uma cópia datada por execução e nunca apagam (`docs/ORCHESTRATOR.md`). As três bases diárias da fase 1 (`ses_go_mapa_leitos`, `ses_go_mortalidade`, `ses_go_regulacao_indicadores`) pesam 36,5, 58,3 e 5,7 MB, perto de 100 MB por dia, ou uns 37 GB por ano se todas as cópias ficarem. O espelho precisa manter só as últimas N cópias (sete bastam para o uso descrito aqui), e o código dessa retenção ainda não existe.
- **Volume conferido.** O próprio `src_size` do ledger vira o volume exato que a estimativa mostra ao usuário, no lugar do número estimado.

### Como a interface serviria o espelho

A coleta hospedada continua sendo um job com pasta de saída própria, link assinado e prazo de 48 horas. Só muda o que o job faz por dentro:

1. Antes de enfileirar e na estimativa, o servidor pergunta a um módulo novo de espelho se o pedido (fonte, anos, UF) cai em partições que o ledger tem como `ok` e dentro do prazo de frescor. Sugestão de prazo por cadência: 2 dias para diária, 10 para semanal, 40 para mensal, 400 para anual e 120 para irregular.
2. Se cai, o job vira uma cópia: junta os arquivos das partições na pasta de saída do usuário, sem tocar na origem. Não pode ser link simbólico, porque `list_files` em `guaraci/hosted/artifacts.py` ignora link simbólico de propósito (impede travessia de pasta). Vale link duro, se espelho e saídas ficarem no mesmo volume, e cópia, se não ficarem; em ambos os casos o custo de disco passageiro fica abaixo do teto de 2 GB por coleta.
3. Se o pedido é mais fino que a partição (um intervalo de datas dentro do ano, um município), a primeira versão não tenta filtrar: segue à origem como hoje. Filtrar o CSV em fluxo dentro do espelho é possível, mas gasta CPU e entra nos 120 minutos de teto, e fica como segunda etapa.
4. A regra de escolha entre espelho e origem é: base com origem alcançável e espelho vencido vai à origem; base com origem inalcançável (FTP fechado) e espelho existente é servida do espelho, com aviso na tela de que a cópia é de tal data. É nesse segundo caso que o espelho tira bases hoje "Indisponíveis agora" da lista de bloqueadas.

O ponto de ligação com a interface é o mesmo que a sonda de origens usa (`guaraci/hosted/availability.py`, mantida por outra frente e por isso não tocada aqui): a disponibilidade de uma base passa a ser "origem alcançável ou espelho fresco". O módulo de espelho só precisa expor uma consulta barata, sem varrer disco, que devolva as partições, a data e o tamanho a partir do ledger.

### O que depende do FTP 21 e o que depende de disco

| Depende de | O que fica travado | Como destravar |
|---|---|---|
| Saída FTP 21 e portas passivas liberadas (pedido à infraestrutura) | As 29 bases do DATASUS, do SIGTAP e do MTE por FTP, entre elas `sim`, `sinasc`, `sinan` e as 19 pequenas. O orquestrador também precisa do FTP para listar e comparar o tamanho na origem. | Liberar a porta. Alternativa sem a liberação: rodar o orquestrador numa máquina que alcance o FTP e enviar a árvore ao servidor por `rsync` pela porta SSH. A árvore é só arquivos mais o `_ledger.csv`, mas a fusão do ledger vindo de fora não foi testada, e a atualização ficaria manual ou presa a outra máquina. |
| Disco de 100 GB de fato (hoje são 46 GB) | Tudo além de uma parte da fase 1, e `sim`, `sinasc` e a fase 2 por inteiro. | Confirmar o volume com a infraestrutura. Com 46 GB, entra só a fase 1 parcial, as menores primeiro (154 bases abaixo de 0,1 GB somam 2,82 GB). |
| Espelho e saídas no mesmo volume | Link duro ao servir. Sem isso, a cópia dobra o uso por 48 horas, dentro da reserva de 15 GB. | Montar as duas pastas no mesmo sistema de arquivos. |

A fase 1 é a única que não depende de nenhum dos dois pedidos além do disco, e por isso é o primeiro passo de qualquer cenário.

### O que este plano não verificou

- O ranking de uso real das fontes, que está no banco do servidor.
- A taxa de compressão do CSV e a memória do orquestrador ao decodificar arquivo do DATASUS.
- Se os tamanhos dos três instantâneos diários valem por cópia.
- A reserva de 15 GB para saídas e de 5 GB para o ambiente, que são premissas.
- Se o `rsync` pela porta SSH do servidor está liberado para a conta `sabia`.
