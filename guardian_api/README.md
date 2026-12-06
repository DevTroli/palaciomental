<p align="center">
  <img src="../docs/assets/palacio-mental-banner.svg" alt="Palácio Mental" width="100%">
</p>

<p align="center">
  <a href="../README.md">Projeto</a> ·
  <a href="../docs/arquitetura-multi-tenant-rls.md">Arquitetura</a> ·
  <a href="../docs/matriz-permissoes-e-convite-multi-tenant.md">Permissões</a> ·
  <a href="../postman/README.md">Testes</a>
</p>

## API · Guardião de Contexto

API Python independente do Django para verificar links e publicar a saúde do serviço.
A API, o processamento e as migrations executam em Python. O deploy requer a configuração abaixo.

## Funcionamento

```text
Django → fila de sincronização → worker Django → API Python → PostgreSQL
                                                   ↓
                                    links · monitoramento · alertas
                                                   ↓
                                        página pública de status
```

A API e o processamento assíncrono compartilham um processo Python. A fila,
os resultados e os incidentes ficam no PostgreSQL. O worker Django continua
sincronizando os dados entre as aplicações.

## Executar localmente

Siga a configuração de `.env` do [README principal](../README.md) e execute:

```sh
docker compose up --build
```

O Compose usa a imagem Python, aplica migrations antes da API e mantém mídia e
e-mail locais. API: `http://localhost:8080`; documentação: `/docs`.
Não execute um segundo processador junto ao modo padrão `api`.

## Release sem Java

### Sondagem institucional

O worker Django sincroniza os domínios das organizações ativas. As páginas de
entrada são monitoradas automaticamente. A sondagem autenticada publica em
`POST /v1/guardiao/sondagens`, com o token de serviço e a origem HTTPS exata.
A API identifica a organização pelo domínio sincronizado nos últimos 10 minutos;
origens desconhecidas ou vencidas são recusadas. `STATUS_TENANT_PROBE_HOST` não
é mais utilizada e pode ser removida após o deploy desta alteração.

Para testar jornadas internas, execute `verificar_jornadas_institucionais` por
organização, com conta dedicada e referências de projeto, programa e turma daquele
tenant. Cada execução usa `PM_PROBE_USERNAME` e `PM_PROBE_PASSWORD`; não compartilhe
contas entre organizações. A descoberta de domínios não cria contas nem executa
login automaticamente. Os resultados ficam separados por organização; se o login
falhar, as jornadas dependentes não são registradas.

A mesma imagem oferece dois comandos principais:

| Comando | Finalidade |
|---|---|
| `python -m guardian_api migrate` | Aplicar migrations e conceder acesso à role da API |
| `python -m guardian_api api` | Iniciar HTTP e processamento |

O release usa `POSTGRES_HOST`, `POSTGRES_PORT` e `POSTGRES_DB` da API,
com `GUARDIAO_MIGRATION_USER` e `GUARDIAO_MIGRATION_PASSWORD` separados.
A role `POSTGRES_USER` deve existir sem `SUPERUSER` ou `BYPASSRLS`.
Não é necessária uma URL JDBC nem um executor Flyway.

Os scripts existentes e seus checksums são preservados. A tabela
`guardiao.flyway_schema_history` permanece como registro compatível dos releases;
seu nome não implica dependência do Flyway. Divergências interrompem o release.
Falhas revertem a transação, sem reparo automático. Não execute o executor antigo
e o novo simultaneamente.

`PORT` usa 8080. Fora do Railway, `FORWARDED_ALLOW_IPS` aceita IPs ou redes dos
proxies confiáveis; vazio desabilita cabeçalhos de proxy. Essa lista rejeita `*`.
`STATUS_MONITOR_ENABLED=true` ativa as coletas, sem configuração de perfis.
Mantenha desligado em testes que não devam consultar destinos externos.
O token permanece compartilhado com Django e seu worker. HTTP local é proibido
no ambiente Railway `production`.

## Validar

Use um PostgreSQL **descartável**, sem volumes ou dados existentes:

```sh
python -m venv /tmp/pm-guardian-python
/tmp/pm-guardian-python/bin/pip install -r guardian_api/requirements-test.txt
docker run --rm -d --name pm-guardian-python-test \
  -e POSTGRES_PASSWORD=disposable-test-only \
  -p 127.0.0.1:55447:5432 postgres:16-alpine
docker exec pm-guardian-python-test pg_isready -U postgres
# Execute após o banco estar pronto.
GUARDIAN_TEST_POSTGRES=1 /tmp/pm-guardian-python/bin/python \
  -m guardian_api.tests.run_ci
docker stop pm-guardian-python-test
```

O executor de CI falha se algum teste for pulado. A suíte cobre contratos,
autenticação, SSRF, fila, histórico, permissões, incidentes e alertas simulados.

### Integração completa

Na raiz do repositório, execute:

```sh
python scripts/verificar_guardiao_compose.py
```

O ensaio cria um projeto Docker temporário com credenciais fictícias, sem usar seu
`.env` ou volumes existentes. Verifica criação, processamento, consulta e exclusão
do link através do worker Django. Ao terminar, remove apenas seus próprios
containers e volumes. Docker Compose com suporte a `--wait` é necessário.

## Evidências e pendências

- **48 testes aprovados**, sem skips, com PostgreSQL descartável.
- **256 testes Django aprovados**, com PostgreSQL, Redis e role comum; sem skips.
  Comando: `python manage.py test plataforma core --parallel 2 --noinput`.
- Imagem Python construída; release V1–V12 e processamento da fila exercitados.
- Testados bloqueio SSRF, resposta 401, página pública e exclusão de link de teste.
- Compose iniciado com Django, Redis, PostgreSQL e API saudáveis.
- Fluxo real Django → worker → API → consulta validado com RLS global e bloqueio de destino privado.
- Comparação local após 400 requisições: Python **66 MiB**, Java **147,5 MiB** com heap limitado a 128 MiB.
  Quatro clientes, alternando ping e status público; monitor habilitado, sem destinos externos configurados.
  Tempo total: Python 0,96 s; Java 0,68 s. Medição pontual, sem projeção garantida de fatura.
- Código, build e job Java removidos; histórico SQL preservado.
- Nenhuma alteração em produção ou entrega real de alertas.

A suíte emite um aviso de depreciação do adaptador HTTPX do Starlette.
A reversão de código pode usar a versão anterior enquanto o schema permanecer
compatível. Qualquer troca de produção exige backup e um único processador ativo.

## Preparar produção

No serviço API existente, use o repositório na raiz e `guardian_api/Dockerfile`.
A imagem inicia com `python -m guardian_api api`. Remova comandos anteriores de inicialização
que substituam esse comando. Configure o pre-deploy como `python -m guardian_api migrate`.
O serviço web Django e o worker de sincronização mantêm seus comandos atuais.

| Configuração | Uso |
|---|---|
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` | Mesmo banco atual do Guardião |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | Role de execução, sem superusuário ou BYPASSRLS |
| `GUARDIAO_MIGRATION_USER`, `GUARDIAO_MIGRATION_PASSWORD` | Role responsável pelo schema e pelo release |
| `GUARDIAO_SERVICE_TOKEN` | Mesmo segredo no Django e no worker |
| `DJANGO_APP_URL` | Diagnóstico de prontidão do Django |
| `STATUS_MONITOR_GLOBAL_URL` | URL pública HTTPS; se ausente, usa `DJANGO_APP_URL` |
| `STATUS_MONITOR_ENABLED` | Começar com `false`; ativar após validar comunicação |
| `GUARDIAO_LOCAL_HTTP` | `false` em produção |
| `TRUST_RAILWAY_PROXY` | `true` após conferir as condições de rede abaixo |
| `FORWARDED_ALLOW_IPS` | Lista explícita para outros ambientes; deixar ausente no modo Railway |
| `SWAGGER_ENABLED` | `false`, ou ativação deliberada da documentação em `/docs` |

O domínio da API continua no serviço atual, com porta de destino igual a `PORT` (padrão 8080).
No Railway, ative `TRUST_RAILWAY_PROXY=true` somente quando todos os serviços do
ambiente forem confiáveis e a API não tiver proxy TCP público. Deixe
`FORWARDED_ALLOW_IPS` ausente. Esse modo aceita cabeçalhos encaminhados por qualquer
origem que alcance o container: o limite de confiança é o ambiente inteiro.
O código exige contexto Railway, mas não consegue verificar essas condições de rede;
revise-as ao adicionar serviços ou mudar a exposição da API.

O edge HTTPS sobrescreve os cabeçalhos encaminhados; a rede privada pode enviá-los
diretamente. O token continua obrigatório e requisições identificadas como HTTP
continuam recusadas. Não use IPs observados do edge como configuração permanente.
[Referência Railway](https://station.railway.com/questions/railway-https-ingress-stable-proxy-cid-a5975383).
Remova variáveis de JVM, perfis Java e URL JDBC depois da troca.

No serviço API, as opções antigas sem uso são `JAVA_TOOL_OPTIONS`,
`SPRING_PROFILES_ACTIVE`, `SPRING_APPLICATION_JSON`,
`SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE`, `SPRING_DATASOURCE_HIKARI_MINIMUM_IDLE`,
`SERVER_TOMCAT_THREADS_MAX`, `SERVER_TOMCAT_THREADS_MIN_SPARE` e
`GUARDIAO_MIGRATION_JDBC_URL`. Após configurar a confiança no proxy, remova
`SERVER_FORWARD_HEADERS_STRATEGY` e `SERVER_TOMCAT_REMOTEIP_INTERNAL_PROXIES`.

Mantenha `GUARDIAO_SERVICE_TOKEN` igual na API, no Django e no worker. A linguagem
compartilhada não autentica a comunicação entre processos.
Discord, Resend e Safe Browsing conservam suas variáveis existentes; confira destinatários antes de ativar canais.

**Sequência:** backup confirmado → parar o processador anterior → release Python → validar API e worker
→ ativar monitor → testar canais controlados. O domínio e o banco não precisam ser recriados.

Antes de aprovar o deploy, confira: histórico validado; ping `pong`; operação sem token `401`;
operação autenticada por HTTPS aceita; link autorizado processado; coletas globais e institucionais atuais.
Uma falha de banco deve aparecer como indisponibilidade, sem histórico saudável inventado.

**Reversão:** pare o processador Python e volte à imagem anterior com a configuração anterior.
Os scripts SQL V1–V12 permanecem compatíveis. Não rode ambos os processadores durante a troca.
A implantação real, o reconhecimento do proxy, os canais externos e a economia no Railway
continuam dependendo de validação no ambiente de produção.
