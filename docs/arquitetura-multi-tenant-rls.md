<p align="center">
  <img src="assets/palacio-mental-banner.svg" alt="Palácio Mental: projetos, colaboração e acompanhamento." width="100%">
</p>

<p align="center">
  <a href="../README.md">Projeto</a> ·
  <a href="matriz-permissoes-e-convite-multi-tenant.md">Permissões</a> ·
  <a href="../guardian_api/README.md">API e monitoramento</a> ·
  <a href="../postman/README.md">Testes</a>
</p>

## Arquitetura · visão geral

O **Django concentra a aplicação**: interface, contas, projetos e regras institucionais. A API FastAPI executa o Guardião de links e o monitoramento. Um worker Django conecta os dois serviços.

| 🌐 Entrada | 🧩 Aplicação | 💾 Persistência |
|---|---|---|
| Domínio global ou domínio da organização. | Django renderiza páginas e valida ações; Guardião Python verifica links e disponibilidade. | PostgreSQL mantém os dados; Redis auxilia sessões e rankings. |

## Da navegação ao resultado

| Etapa | O que acontece |
|---|---|
| **1 · Acesso** | O domínio identifica o espaço global ou uma organização. |
| **2 · Autorização** | Django valida sessão, afiliação, papel e acesso ao conteúdo. |
| **3 · Operação** | Formulários e serviços consultam ou gravam no PostgreSQL, com o escopo correto. |
| **4 · Resposta** | Templates, CSS e JavaScript apresentam o resultado; arquivos de mídia usam o storage configurado. |
| **5 · Verificação de links** | Alterações entram na fila; o worker envia ao Guardião Python e traz resultados para a interface. |

A interface é renderizada no servidor. O navegador não acessa diretamente o banco nem recebe o token de comunicação entre Django e Guardião.

## Componentes e infraestrutura

| Componente | Responsabilidade |
|---|---|
| **Django + Gunicorn** | Aplicação web, autenticação, permissões, projetos, programas, turmas, grupos e agenda. |
| **Templates + WhiteNoise** | Páginas HTML e arquivos estáticos da interface. |
| **PostgreSQL** | Dados de negócio, sessões, fila persistente e schema `guardiao`. |
| **Redis** | Cache, apoio às sessões e projeções de ranking; não define autorização. |
| **Worker Django** | Sincronização de links, organizações e notificações com o Guardião Python. Processo separado, sem domínio público. |
| **FastAPI / Python** | Disponibilidade de links, avaliação de ameaças, central de status e incidentes. |
| **Cloudflare R2** | Mídia quando habilitado; desenvolvimento usa armazenamento local. |
| **Resend** | Envio de e-mails quando configurado; desenvolvimento usa console. |
| **Safe Browsing / Discord** | Integrações opcionais de avaliação de ameaças e alertas da equipe. |

O deploy utiliza **Railway** para os serviços e bancos. **Cloudflare** atua no DNS e, nos domínios com proxy habilitado, na entrada HTTPS. O [Compose](../compose.yaml) reproduz os serviços locais; variáveis determinam quais integrações externas ficam ativas.

Esta visão descreve as responsabilidades do software, não um inventário em tempo real de réplicas, custos ou serviços ativos.

## Global e organizações

Uma instalação atende vários ambientes. Cada organização é um **tenant**, identificado pelo hostname cadastrado, com identidade visual e afiliações próprias.

| Espaço global | Espaço institucional |
|---|---|
| Projetos pessoais, com `organizacao_id = NULL`. | Projetos vinculados à organização corrente. |
| Vitrine pessoal/pública conforme visibilidade. | Programas → turmas → grupos → projetos. |
| Contas e perfis compartilhados na plataforma. | Papel e acesso definidos pela afiliação local. |

Compartilhar uma conta não compartilha permissões. O acesso institucional exige organização e afiliação ativas; as [regras por papel](matriz-permissoes-e-convite-multi-tenant.md) continuam valendo dentro do tenant.

## Isolamento · aplicação e banco

O Django valida **papel, autoria e visibilidade**. O PostgreSQL aplica **RLS** para limitar os dados alcançados por consultas que omitam filtros de organização.

| Escopo | Acesso |
|---|---|
| 🏛️ Institucional | Dados da organização identificada pelo domínio. |
| 🌐 Global | Projetos pessoais, próprias afiliações e caixa pessoal. |
| ⚙️ Interno | Operações administrativas e tarefas autorizadas. |
| 🔒 Ausente | Acesso negado às tabelas protegidas. |

O middleware define organização e usuário e restaura o contexto ao terminar a requisição.

<details>
<summary><strong>Cobertura das políticas</strong></summary>

| Dados | Regra |
|---|---|
| Projetos e interações | Escopo do projeto, incluindo equipe, comentários, votos, histórico e colaboração. |
| Agenda | Organização corrente; sem acesso pelo escopo global. |
| Programas, turmas e grupos | Organização do programa, incluindo participação e convites. |
| Links e referências | Projeto ou turma de origem. |
| Vínculos institucionais | Projeto e turma da mesma organização; grupo da mesma turma. |
| Afiliações e convites | Organização corrente; no global, leitura das próprias afiliações. |
| Notificações | Destinatário e ambiente; incidentes globais também aparecem no tenant. |
| Fila do Guardião | Leitura pelo link visível; escrita e pendências de links excluídos pelo fluxo interno. |

Avisos antigos mantêm o vínculo pelo domínio cadastrado na URL, sem reescrever registros.

</details>

<details>
<summary><strong>Validar, aplicar e reverter</strong></summary>

**Verificar a role de execução:**

```sh
docker compose exec django python manage.py pm_rls_status --strict
```

| Momento | Ação |
|---|---|
| Antes do deploy | Confirmar backup e credenciais de migration. |
| Aplicação | Executar `python manage.py migrate` com a role de migrations. |
| Conferência | Executar `pm_rls_status --strict` com a role da aplicação; testar convites, colaboração, referências e caixa de entrada. |
| Reversão | Coordenar código e banco; executar `python manage.py migrate plataforma 0044` em janela operacional. |

As migrations **0045–0049** adicionam políticas sem excluir ou renomear dados. A reversão retira essa ampliação e mantém o RLS anterior de projetos e agenda. Ensaie aplicação e reversão em banco descartável antes de produção.

</details>

<details>
<summary><strong>Limites de segurança</strong></summary>

- Permissões por papel, autoria e visibilidade continuam no Django.
- Organização, domínio e identidade visual são consultados para resolver o ambiente antes do escopo; esses cadastros não devem conter segredos.
- Superusuários e roles com `BYPASSRLS` ignoram as políticas. Use uma role comum na aplicação.
- O contexto é definido pela aplicação. Credenciais de banco comprometidas ou execução arbitrária de SQL podem alterá-lo.
- O token interno do Guardião tem alcance entre organizações e fica somente nos serviços confiáveis.

</details>

<details>
<summary>Falhas, arquivos e tarefas de apoio</summary>

- **Redis:** o ranking exibido é ordenado diretamente pelo PostgreSQL; sessões têm suporte no banco quando o cache falha. Rebuilds respeitam o escopo global ou institucional.
- **Guardião:** falhas mantêm alterações na fila para retentativa. Ler um projeto não depende de uma nova verificação bem-sucedida. Sem avaliação de ameaça, o resultado é “não verificado”.
- **Mídia:** logo e capa são públicas, normalizadas e recebem novas chaves por upload. Não envie conteúdo privado ao bucket público de identidade.
- **Monitoramento:** Guardião Python consulta páginas e registra incidentes. A sondagem autenticada é um executor opcional, com conta dedicada; seus resultados só entram no painel quando a publicação é configurada.
- **Segredos:** ficam no ambiente de cada serviço. Chamadas protegidas entre Django e Guardião Python usam token compartilhado e HTTPS em produção.

</details>

<details>
<summary>Organização do código e evolução do banco</summary>

| Caminho | Conteúdo |
|---|---|
| `plataforma/` · `core/` | Domínio, regras, views, fila, sessões e rankings. |
| `setup/` | Configuração, rotas e integração dos componentes Django. |
| `templates/` · `static/` | Interface e identidade visual. |
| `guardian_api/` | Serviço Guardião Python, migrations SQL e painel de status. |
| `docker/` · `scripts/` | Inicialização local e automação. |
| `postman/` · `.github/workflows/` | Jornadas HTTP e validação contínua. |

Migrations Django e Guardião são independentes. O release da API aplica os scripts SQL com Python antes da troca do serviço; o worker não executa migrations web. Consulte o [guia operacional da API](../guardian_api/README.md#preparar-produção).

O app Django e suas tabelas usam `plataforma`. Bancos com o identificador antigo exigem transição coordenada antes das migrations.

</details>
