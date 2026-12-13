# Guaraci hospedado

Com `GUARACI_MODE=hosted`, o Guaraci deixa de ser uma ferramenta que cada pessoa instala e passa a rodar num servidor compartilhado, com a mesma interface web. Quem usa só precisa de navegador e de uma conta aprovada. Sem a variável, nada muda: a API continua local, sem login e sem registro de uso.

O código do modo fica em `guaraci/hosted/`; a fila multiusuário, em `guaraci/services/jobs.py` com a política de `guaraci/services/job_policy.py`; e o material de implantação, em `deploy/hospedado/`.

## Como funciona

Sem o Google configurado, a pessoa cria a conta pela própria interface (nome, e-mail, instituição, finalidade, senha e aceite da política de privacidade). Com `GUARACI_OPEN_SIGNUP=true`, a conta nasce aprovada e a pessoa entra logo em seguida; o administrador bloqueia pelo painel quem não deve usar, e as cotas e os limites de volume valem para todos. Sem essa opção, a conta fica pendente até um administrador aprovar no painel. Com o login do Google configurado, a pessoa entra pelo botão "Entrar com Google" e a senha passa a valer só para administrador, como acesso de emergência; a mesma `GUARACI_OPEN_SIGNUP` libera toda conta Google com e-mail verificado e, sem ela, só quem está em `GUARACI_PREAPPROVED_EMAILS` entra direto. Se `GUARACI_CONTACT` tiver um e-mail ou um endereço https, a interface mostra o link "Fale conosco" no menu e na tela de entrada. Depois do login, ela navega pelo catálogo e pede coletas como na versão local. A diferença é que a coleta entra numa fila no servidor e, quando termina, os arquivos aparecem para download por links assinados, válidos por 6 horas. Os arquivos ficam no servidor por 48 horas e então são apagados.

A fila roda dentro do processo da API, por isso o serviço sobe com **um único processo** do uvicorn. As vagas são divididas em rodízio: com duas vagas e um usuário com três coletas na fila, quem chega depois não espera as três terminarem.

### Proteções

| Risco | Proteção | Onde |
|---|---|---|
| Senha vazada do banco | Hash Argon2; só o hash é guardado | `hosted/accounts.py` |
| Login com Google | Fluxo de código com PKCE; `state` de uso único, válido por 10 min e preso ao navegador por cookie próprio; `nonce`, emissor, audiência e validade do `id_token` conferidos; só e-mail verificado pelo Google; conta presa ao `sub` do Google depois do primeiro login | `hosted/google.py`, `hosted/runtime.py` |
| Força bruta no login | Bloqueio após 5 falhas por e-mail ou 20 por IP em 15 min, com espera crescente de 60 s até 1 h; mensagem igual para e-mail inexistente e senha errada | `hosted/accounts.py` |
| Roubo de sessão | Cookie `__Host-` HttpOnly, Secure e SameSite=Lax; no banco fica só o SHA-256 do token; sessão vence após 12 h sem uso | `hosted/accounts.py`, `hosted/runtime.py` |
| Requisição forjada (CSRF) | Token por sessão no cabeçalho `X-CSRF-Token` e conferência do `Origin` | `hosted/runtime.py` |
| Excesso de requisições | Balde de fichas por IP (120/min), login (10/min), cadastro (5/h), estimativa (30/h) e coleta (30/h); corpo de POST limitado a 64 KB | `hosted/ratelimit.py`, `hosted/runtime.py` |
| Cadastro em massa por script | Desafio próprio de prova de trabalho (SHA-256, estilo ALTCHA) com assinatura HMAC, validade de 15 min, tempo mínimo de 2 s e uso único, mais campo-armadilha escondido; desliga com `GUARACI_CAPTCHA=false` | `hosted/captcha.py`, `hosted/runtime.py` |
| Servidor sobrecarregado | 2 coletas simultâneas no total, 1 por usuário, 3 ativas por usuário, 10 por dia, 40 na fila inteira; recusa nova coleta com menos de 5 GB livres | `services/job_policy.py` |
| Coleta gigante | Estimativa de volume antes de enfileirar (recusa acima de 2 GB) e corte em execução por volume e por tempo (120 min) | `services/jobs.py` |
| Acesso a arquivo alheio | Pasta de saída imposta pelo servidor por usuário e por coleta; job de outro usuário responde 404; link de download assinado com HMAC e sem travessia de pasta | `services/jobs.py`, `hosted/artifacts.py` |
| Vazamento de caminho do servidor | Respostas da API saem sem o caminho da raiz de saídas | `hosted/runtime.py` |
| Rotas que só fazem sentido local | `/docs`, `/openapi.json`, `/downloads/*` e "abrir pasta" respondem 404 | `hosted/runtime.py` |
| Página embutida em outro site, XSS | CSP com `script-src 'self'`, `frame-ancestors 'none'`, `X-Content-Type-Options`, HSTS | `hosted/runtime.py` |

Todos os números acima são o padrão de `hosted/settings.py` e mudam pelo arquivo de ambiente (`deploy/hospedado/guaraci.env.example`).

### Registro de uso

Ficam registrados visitas à página (inclusive de quem não entrou), cadastro, login (com o método, senha ou Google, e com falhas e bloqueios), saída, telas visitadas, estimativas, coletas pedidas, recusadas, canceladas e refeitas, downloads e ações de administração, cada um com data, usuário, sessão, IP e navegador. O painel de administração mostra visitas e visitantes distintos, usuários ativos, IPs distintos, logins (no total e por conta), coletas e downloads por dia, as fontes mais pedidas, as telas mais vistas e a jornada de cada usuário.

Como IP é dado pessoal, o registro segue a política de `/privacidade`: depois de 30 dias o IP é reduzido à rede (/24 no IPv4, /48 no IPv6) e o navegador vira só a família; depois de 365 dias o evento é apagado. A exclusão de uma conta desliga dela os eventos que restarem. A faxina roda a cada 15 minutos dentro do próprio serviço.

### Falhas

Toda falha de coleta, de estimativa ou de rota é classificada pelo lado em que aconteceu (`guaraci/services/error_kinds.py`) e gravada na tabela `errors` do banco, com o traceback, os parâmetros pedidos, a fonte, a coleta e o usuário. A pessoa vê só o lado e uma explicação traduzida, com o detalhe técnico curto e o número do registro; o traceback fica com a administração.

| Categoria | Lado | Exemplo |
|---|---|---|
| `unreachable` | fonte ou rede | conexão sem resposta (FTP bloqueado na saída, servidor fora do ar) |
| `upstream` | fonte | resposta com erro, incompleta ou quebrada |
| `not_found` | recorte | arquivo ou período que a fonte não tem |
| `invalid` | recorte | filtro que não vale para a fonte |
| `limit` | recorte | passou do teto de volume ou de tempo do servidor |
| `no_files` | fonte | coleta terminou sem nenhum arquivo |
| `internal` | Guaraci | defeito do próprio código |

A aba "Falhas" do painel mostra o resumo por categoria e fonte e, ao clicar, o traceback. Para trazer o registro para casa e transformar em teste:

```bash
GUARACI_SSH=sabia@<servidor> GUARACI_SSH_PORT=<porta> bash deploy/hospedado/baixar-falhas.sh 30
```

O arquivo vai para `data/falhas/`, fora do git. As falhas seguem o mesmo prazo de 365 dias dos eventos.

### Bases sem acesso à origem

Vinte e nove bases do catálogo dependem de FTP: as do DATASUS (`ftp.datasus.gov.br`), o SIGTAP (`ftp2.datasus.gov.br`) e a RAIS e o CAGED (`ftp.mtps.gov.br`). O mapa de cada modo de fonte para o seu servidor fica em `guaraci/services/origins.py`. A cada `GUARACI_ORIGIN_PROBE_SECONDS` segundos (600 por padrão; 0 desliga), o servidor abre uma conexão na porta 21 de cada um deles. Base cujo servidor não respondeu no último teste aparece no catálogo com o selo "Indisponível agora" e o motivo, e as rotas de estimativa, de coleta e de nova tentativa devolvem 503 com a explicação. Quando todos os servidores FTP falham juntos, o motivo apontado é a rede do servidor do Guaraci; quando falha só um, é a fonte. Servidor ainda não testado conta como disponível, e a base reabre sozinha no primeiro teste que passar, sem reiniciar o serviço. `GET /admin/origins` mostra o estado de cada servidor e a lista das bases bloqueadas.

O teste cobre só a porta de controle (21). Se ela abrir e as portas passivas de dados continuarem fechadas, a base reabre, mas a coleta falha por `unreachable` e aparece na aba "Falhas".

### Espelho local das bases de câncer

Com `GUARACI_MIRROR_ROOT` apontando para uma pasta, o servidor passa a ter uma cópia em Parquet de quatro bases de FTP: `siscan_csv`, `siscan`, `painel_oncologia` e `sim`. A cópia é montada fora do servidor, numa máquina que alcança o FTP, e enviada por SSH (`scripts/espelho_montar.py` e `scripts/espelho_enviar.py`). Enquanto a origem responde, nada muda: a coleta vai ao FTP. Quando a sonda da porta 21 marca a origem como fora, a base com cópia deixa de aparecer como "Indisponível agora", a estimativa e a coleta saem do espelho, e o job traz o aviso "cópia de dd/mm/aaaa". O campo `mirror` de `/sources` (data, anos, tamanho) e a chave `mirror` de `GET /admin/origins` dizem o que o servidor guarda. A cópia entrega CSV e Parquet por fonte, grupo, ano e UF; pedido com filtro mais fino (município, sexo, causa básica) ou em SQLite recebe 503 com a explicação, até a origem voltar. O desenho, os tamanhos medidos e os limites estão em `docs/hospedado-espelho.md`.

### Bem-te-vi em `/bem-te-vi/`

Com `GUARACI_BEMTEVI_DIR` apontando para uma pasta que existe (`/home/sabia/bem-te-vi/atual`, o link que o `deploy/bem-te-vi/publicar.sh` do Bem-te-vi atualiza), o serviço entrega o site estático em `https://guaraci.sabiadatalake.com.br/bem-te-vi/`, endereço provisório até haver subdomínio próprio. O build precisa sair com `--base=/bem-te-vi/`, como o `publicar.sh` faz. O caminho é público (dado agregado, sem identificação de pessoa); `GUARACI_BEMTEVI_PUBLIC=false` exige login. A pasta é lida a cada requisição: publicar uma versão nova (trocar o link `atual`) não pede reinício, só definir ou mudar a variável pede.

- JSON, JS, CSS, SVG e HTML saem em gzip, comprimidos uma vez por arquivo e guardados em memória (até 48 MB). O gzip vale só para esse caminho, porque nos downloads das coletas comprimiria arquivos grandes sem ganho.
- `index.html` e `data/` revalidam por ETag; `assets/` com hash no nome são `immutable` por um ano.
- Na CSP, só nesse caminho, `img-src` aceita `blob:` (exportar o gráfico em PNG) e cada HTML autoriza pelo hash o próprio script embutido de pré-pintura do tema.
- O Guaraci aponta para o painel: `/auth/me` devolve `bemtevi_url` (`"/bem-te-vi/"` ou `null`), e a interface mostra o link no cabeçalho e, nas fontes `inca_rhc`, `painel_oncologia`, `sim` e `siscan_csv`, o atalho `/bem-te-vi/?a=cancer&b=<rhc|painel|sim|siscan>`.
- A visita à página entra no rastreamento como `bemtevi_visit` e aparece no painel de administração. As leituras do site (GET em `/bem-te-vi`) têm balde próprio no limite por IP, `GUARACI_RATE_BEMTEVI_PER_MINUTE` (600 por padrão), separado do `GUARACI_RATE_IP_PER_MINUTE` do Guaraci: cada carga do painel pede algumas dezenas de arquivos, e um laboratório inteiro costuma sair pelo mesmo IP.

### Saúde das origens HTTP

Para as demais bases, o servidor mede se a origem está respondendo. A cada `GUARACI_HTTP_PROBE_SECONDS` segundos (0 desliga, que é o padrão do código; o exemplo do `guaraci.env` sugere 1800), ele faz uma chamada leve (HEAD, ou GET de um byte quando o servidor recusa HEAD) numa URL de cada host do catálogo, uma por vez e com pausa de 2 s entre elas. O mapa de fonte para URL fica em `guaraci/services/origins.py` (portal CKAN pelo `status_show`, as demais pelo modo da fonte). O resultado entra num histórico de 12 sondas por host, em memória, e classifica a origem em `ok`, `lenta`, `fora` ou `bloqueada`:

- `lenta`: o tempo passa de 3 vezes a mediana das últimas sondas `ok` do mesmo host e fica pelo menos 1,5 s acima dela (com ao menos 4 sondas de base), ou passa de 10 s;
- `fora`: sem resposta no tempo (8 s), erro de conexão ou 5xx;
- `bloqueada`: 401, 403 ou 429, ou o desafio de um WAF (cabeçalho `cf-mitigated` e afins).

Diferente do FTP, aqui só se avisa: `/sources` traz o campo `origin_health` (status, host, ms, desde quando), a interface mostra o selo "Origem lenta", "Origem sem resposta" ou "Origem bloqueada" no cartão e o aviso no formulário, e a coleta continua liberada. A aba "Origens" do painel e `GET /admin/origins` (chave `http`) mostram o histórico de cada host.

### Estimativa pré-calculada

Com `GUARACI_ESTIMATE_PRECOMPUTE=true`, uma tarefa de fundo roda a estimativa de cada fonte com os parâmetros padrão do formulário, uma fonte por vez, com `GUARACI_ESTIMATE_SPACING_SECONDS` (30) entre elas, só na janela `GUARACI_ESTIMATE_WINDOW` (horas do servidor, `2-6` por padrão) e só quando não há coleta rodando. Cada resultado vale `GUARACI_ESTIMATE_MAX_AGE_DAYS` (7) e fica em `source_estimates.json`, ao lado do banco (descartável). Pulam-se as fontes sem estimativa, as indisponíveis e as que têm parâmetro obrigatório sem padrão; fonte que falha tenta de novo depois de 24 h. O cartão mostra "~X arquivos, Y MB, DD/MM" e o formulário, "Cerca de X arquivos e Y MB, estimado em DD/MM com os filtros padrão" (campo `estimate` em `/sources`).

## Implantação no VLXGUARACI

A máquina é um Debian 13 com Python 3.13, sem Docker e sem sudo para a conta `sabia`. O serviço escuta HTTP na porta 8080 e o TLS termina no proxy reverso da UTFPR, que publica `guaraci.sabiadatalake.com.br`.

```bash
git clone https://github.com/autoaihub/guaraci.git ~/guaraci
cd ~/guaraci && git checkout feat/guaraci-hospedado   # enquanto não estiver na main
bash deploy/hospedado/instalar.sh
nano ~/guaraci.env          # GUARACI_PROXY_IP e GUARACI_CONTACT
set -a; . ~/guaraci.env; set +a
.venv/bin/guaraci admin create --email <e-mail do administrador>
bash deploy/hospedado/instalar.sh --servico
```

O `instalar.sh` cria o ambiente (com `python3 -m venv` ou, se o Debian não tiver o `python3-venv`, com o `uv` instalado na conta), instala os extras `datasus`, `api` e `trabalho`, gera `~/guaraci.env` com segredo novo e permissão 600 e confere se a API carrega no modo hospedado. Com `--servico`, registra a unidade de usuário do systemd.

A unidade de usuário só continua no ar sem sessão aberta se o administrador da máquina rodar uma vez `sudo loginctl enable-linger sabia`. Sem isso, a alternativa é o crontab da conta:

```
@reboot $HOME/guaraci/deploy/hospedado/iniciar.sh >> $HOME/guaraci-dados/guaraci.log 2>&1
```

Para atualizar: `git pull` e `bash deploy/hospedado/instalar.sh`, seguido de `systemctl --user restart guaraci`. Coletas em andamento no momento do reinício voltam como falha e podem ser refeitas pela interface.

### O que o proxy precisa fazer

- Encaminhar `https://guaraci.sabiadatalake.com.br` para `http://10.10.20.12:8080`, a única porta exposta. A 9000 é o SSH e não deve ir para fora.
- Mandar `X-Forwarded-For` e `X-Forwarded-Proto: https`. O IP do proxy vai em `GUARACI_PROXY_IP`; só dele o Guaraci aceita esses cabeçalhos.
- Não armazenar em cache as respostas (a API depende de sessão) e permitir respostas longas em fluxo, porque o ZIP com todos os arquivos é gerado durante o download. Um tempo de leitura de 10 minutos basta.
- Se possível, liberar a porta 8080 só para o IP do proxy na rede interna.

### O que depende da infraestrutura

- **FTP de saída.** As bases do DATASUS (SIM, SINAN, SIH, SIA, CNES e outras) vêm de `ftp.datasus.gov.br`. A saída na porta 21 e nas portas passivas ficou bloqueada no servidor até 11/12/2026 e hoje está liberada. Se voltar a fechar, essas fontes aparecem como indisponíveis no catálogo (ver "Bases sem acesso à origem"), exceto as que têm cópia no espelho; as que usam HTTPS seguem funcionando.
- **Memória e disco.** Com 4 GB de RAM e 46 GB de disco, o padrão de 2 coletas simultâneas e 2 GB por coleta é o teto prudente. Para coletas maiores, a máquina precisaria de pelo menos 8 GB de RAM e de um volume separado para `GUARACI_OUTPUT_ROOT`.

## Login com Google

1. No [Google Cloud Console](https://console.cloud.google.com/), crie um projeto e configure a tela de consentimento OAuth como **Externo**, com os escopos `openid`, `email` e `profile`. Esses escopos não pedem verificação do Google; publique o app ("Em produção") para que qualquer conta Google consiga entrar.
2. Em **Credenciais**, crie um **ID do cliente OAuth** do tipo **Aplicativo da Web**, com o URI de redirecionamento autorizado `https://guaraci.sabiadatalake.com.br/auth/google/callback`.
3. Ponha o ID e o segredo em `GUARACI_GOOGLE_CLIENT_ID` e `GUARACI_GOOGLE_CLIENT_SECRET` no `~/guaraci.env`, a lista da equipe em `GUARACI_PREAPPROVED_EMAILS` e reinicie o serviço (`systemctl --user restart guaraci`).

O serviço recusa subir com só um dos dois valores do cliente, ou com `GUARACI_PUBLIC_ORIGIN` fora de `https`. Conta que já existia com o mesmo e-mail é vinculada ao Google no primeiro login. Quem não tem conta Google pode criar uma com o próprio e-mail institucional, sem Gmail.

## Administração

Pela interface, o administrador vê o painel, aprova ou recusa pedidos, bloqueia contas, ajusta a cota diária de cada usuário e cancela coletas. Pela linha de comando, com o ambiente carregado:

| Comando | Faz |
|---|---|
| `guaraci admin create --email E` | Cria administrador já aprovado (pede a senha) |
| `guaraci admin list [--status pending]` | Lista as contas |
| `guaraci admin approve E` / `disable E` | Aprova ou bloqueia (bloquear encerra as sessões) |
| `guaraci admin promote E` | Torna administrador |
| `guaraci admin set-password E` | Troca a senha e encerra as sessões |
| `guaraci admin backup ARQUIVO` | Copia o banco com o serviço no ar |
| `guaraci admin errors [--days N] [--json ARQ]` | Lista ou exporta as falhas registradas, com traceback |

O banco (`GUARACI_DB_PATH`) guarda contas, sessões e registros; o estado da fila fica ao lado dele, em `download_jobs.json`. São esses dois arquivos que entram no backup; as saídas das coletas são descartáveis.
