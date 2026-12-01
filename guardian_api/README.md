# Guardião em Python

Migração em desenvolvimento. Não configurar este serviço em produção ainda.

## Progresso

| Etapa | Situação |
|---|---|
| Base HTTP, autenticação e limites | Implementados; testes isolados |
| Entrada na fila, resultados e exclusão idempotente | Implementados; contratos e PostgreSQL testados |
| Verificação HTTP, SSRF e Safe Browsing | Pendente |
| Monitoramento global e institucional | Pendente |
| Incidentes, Discord, e-mail e inbox | Pendente |
| Histórico e página pública independente do Django | Pendente |
| Transição das migrations e execução única do worker | Pendente |
| Comparação de consumo e retirada do Java | Pendente |

## Testar a base

Na raiz do repositório, use um ambiente Python separado do Django:

```sh
python -m venv /tmp/pm-guardian-python
/tmp/pm-guardian-python/bin/pip install -r guardian_api/requirements-test.txt
/tmp/pm-guardian-python/bin/python -m unittest discover -s guardian_api/tests
```

Os testes usam credenciais fictícias e não acessam produção.

### Persistência

A suíte de integração exige um container novo e descartável. Não use um banco
existente. Ela cria um banco de teste e uma role sem permissão para criar tabelas.

```sh
docker run --rm -d --name pm-guardian-python-test \
  -e POSTGRES_PASSWORD=disposable-test-only \
  -p 127.0.0.1:55447:5432 postgres:16-alpine
# Aguarde pg_isready retornar sucesso antes dos testes.
docker exec pm-guardian-python-test pg_isready -U postgres
GUARDIAN_TEST_POSTGRES=1 /tmp/pm-guardian-python/bin/python \
  -m unittest discover -s guardian_api/tests -v
docker stop pm-guardian-python-test
```

Sem `GUARDIAN_TEST_POSTGRES=1`, os dois testes de persistência são explicitamente
pulados. A preparação usa V1–V3 para verificar o contrato da tabela de links;
não valida a transição completa do Flyway.

## Sequência de trabalho

1. **Base concluída:** contrato HTTP, token, limites e escrita atômica da fila.
2. **Próxima etapa:** processamento com concessões, SSRF, DNS fixado e retentativas;
   portar Safe Browsing sem enviar URLs completas ao provedor.
3. **Depois:** monitoramento por tenant, status público, incidentes e entregas.
4. **Preparação da troca:** migrations compatíveis, imagem Python, worker único,
   configuração local e testes ponta a ponta.
5. **Amanhã, se a equivalência passar:** comparar consumo sob carga igual e preparar
   a troca reversível. Não retirar o serviço atual somente para cumprir o prazo.

### Evidências iniciais · 30/11/2026

Base: `daa18cd490ada1938ae0788f6ebfbdd7dd77c91b`, branch `feat/guardiao-python`.

- 11 testes Python aprovados, incluindo dois com PostgreSQL 16 descartável.
- Regressão dos consumidores Django: 29 encontrados, 27 aprovados e dois pulados
  no SQLite. Isso não comprova RLS nem integração ponta a ponta.
- Sem alteração de produção, Compose, CI, migrations ou consumidores Django.
- O cliente de testes emite aviso de depreciação do adaptador HTTPX do Starlette.
- Consumo, latência, processamento de links e status público ainda não medidos
  nesta implementação. Não há economia comprovada nesta etapa.

## Condições para a substituição

- Manter rotas, respostas, autenticação e isolamento atuais.
- Reutilizar os dados e preservar o histórico das 12 migrations existentes.
- Testar concorrência, expiração, reenvio e falhas com PostgreSQL descartável.
- Validar DNS, redirecionamentos e bloqueio de destinos privados antes de verificar links.
- Manter a página de status disponível quando Django estiver fora do ar.
- Executar apenas um processador de tarefas durante a troca.
- Medir RAM e CPU do conjunto API e worker sob a mesma carga.
- Preparar reversão antes de qualquer mudança em produção.

O Java permanece como referência até haver equivalência verificada. Sua retirada
inclui código, build, CI e documentação, sem apagar dados ou histórico do banco.
O deploy e a troca de tráfego dependem de autorização específica.
