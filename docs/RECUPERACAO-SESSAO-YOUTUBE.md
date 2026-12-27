# Recuperar acesso sem repetir login

O navegador do dono, o app ChatGPT/Work, a API YouTube e o armazenamento local de
credenciais são quatro superfícies independentes. Uma janela Edge ou WSL que não
responde não prova que a conta saiu. Um refresh token presente não prova que a
API está autenticada. Um vídeo visível não prova que pertence ao canal esperado.
Não desconecte, apague cookies/senhas, reinstale extensões, troque perfil, copie
tokens, use backend inseguro ou execute `gauth`/novo OAuth por erro genérico.

## 1. Identificar a superfície e preservar o alvo

Registre data/hora, projeto/ambiente, canal esperado, ID exato do vídeo/live,
operação que faltou e último readback real. Preserve pacote aprovado e a
sessão atual. Se houve escrita parcial, não repita cegamente nem altere
metadados aprovados: retome por ID e confira o campo antes de editar de novo.

### Navegador Studio (Edge / ChatGPT Work / Dot)

- Timeout, computador conectado sem resposta, app/aba indisponível ou falha
  no controle não são evidência de logout. Reanexe a conexão/ative a aba
  apropriada uma vez; preserve o perfil e a sessão Edge autenticada. Se a
  aba estiver ocupada por outra tarefa, não interrompa nem navegue por cima
  dela; abra uma aba própria no mesmo Edge/perfil já autorizado, quando seguro.
- Se o aplicativo de controle perdeu a conexão, reiniciar/reconectar o app
  é preferível a relogar o Google. Não feche outras abas, não termine
  processos compartilhados, não altere configurações de rede. Se houver
  intervenção manual obrigatória, descreva somente a etapa observada.
- Reabra o alvo oficial pelo mesmo ID (`studio.youtube.com/video/<id>/edit`
  ou `/editor`) e confira canal/ID e estado. A página efetivamente exigir
  login/conta Google é evidência de necessidade de autenticação; um timeout
  não é. Não pedir login antes de observar esse estado.
- Se o replay ainda está processando, cards e telas finais continuam pendentes.
  Quando elegível, reabra após salvar e leia o campo; preserve a live, nada de
  trim. Recibo manual registra observação, não certifica autenticação remota
  automaticamente. Sem readback, não declarar conclusão.

### API oficial YouTube

Execute a partir do checkout correto pelo Python da venv; a entrada canônica
carrega a configuração sem sobrescrever ambiente explícito. Não chamar
`_read_client` por script ad-hoc sem bootstrap. Nunca imprimir, exportar,
copiar ou registrar valores de credenciais ou conteúdo de `.env`.

```bash
.venv/bin/python -m src.interfaces.cli.main auth-doctor --local-only --expected-channel <UC...>
.venv/bin/python -m src.interfaces.cli.main auth-doctor --expected-channel <UC...> --timeout 40
```

No Windows use `.venv\Scripts\python.exe`. O primeiro comando é apenas
diagnóstico local do provider/conjunto e existência da tríade. O segundo
faz explicitamente preflight de leitura da conta autenticada, usando a
credencial já existente, sem login interativo nem gravação de credenciais.
Não rodar GET de conta sem autorização para aquele escopo. A existência de
blob pelo DPAPI não verifica decriptação, expiração nem vínculo do canal.
O doctor usa o conjunto de credencial selecionado; não troca para outro
conjunto ou backend silenciosamente.

| Resultado local ou remoto | Conduta |
|---|---|
| `LOCAL_PRESENT_NOT_AUTHENTICATED` | Credenciais presentes localmente, não prova acesso; se precisa da API, preflight explícito. |
| `CREDENTIALS_MISSING` | Confirme provider/conjunto; somente se realmente faltar configuração inicial, autorize login inicial específico. |
| `CONFIG_*` | Corrija bootstrap/perfil/provider/conjunto ou conflito de canal; não é revogação. |
| `PROVIDER_BACKEND_BLOCKED`, `PROVIDER_UNAVAILABLE`, `PROVIDER_TIMEOUT`, `DEADLINE_EXCEEDED`, `DIAGNOSTIC_FAILED` | Preserve a credencial; restabeleça WSL/Windows/DPAPI/conexão e repita uma vez. Sem novo login. |
| Canal autenticado divergente | Pare, confirme perfil/canal; nunca escreva usando a conta errada. |
| Falha de rede, 429/5xx, quota, scope ou cliente | Trate a causa específica; não reautorize por timeout/erro genérico. Scope/cliente exigem revisão explícita, não troca automática. |
| Revogação confirmada pelo OAuth (`invalid_grant`) | Informe que o refresh foi rejeitado; só inicie reautorização quando o dono autorizar. |

`configurar --json` continua um checklist local, não health remoto.
`health`/`doctor` legados podem indicar apenas presença de credencial ou
janela do Studio, não autenticação da conta; prefira `auth-doctor`.
`configurar login` e `oauth` são realmente interativos e gravam a
credencial/configuração, portanto não são diagnóstico. A semântica de alias
local `gauth` não é garantida pelo repositório.

## 2. Retomar trabalho

Se a superfície estava instável, revalide o alvo/pacote exato e o último
readback; faça apenas a etapa pedida/autorizada. Se a API de leitura estiver
saudável mas Studio indisponível, registre tarefas pendentes específicas do
Studio. Se Studio estiver autenticado mas API indisponível, use apenas fluxo
manual assistido já aprovado e leia cada campo; não contorne guardas,
cotas, OAuth ou modalidade privada. Não prometa que falhas externas nunca
ocorrerão. Se ambas falham, reporte a causa observada e o que ainda falta,
sem pedir repetidamente credenciais ou declarar conclusão.

Base factual: incidente de 26/12 com chat/Edge e WSL; import direto deixou
provider incorreto, provocando KeyringBackendError; após restabelecer app
ChatGPT/Edge foi possível reutilizar a sessão sem novo login.
