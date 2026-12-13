# Comece aqui: do zero até a primeira live automatizada

Guia para quem **não programa**. Você vai instalar o sistema uma vez, conectar o
seu canal e, depois disso, conversar com um agente de IA (Claude Code ou Codex)
usando frases simples como `preparar a live` e `live ativa`. O agente roda os
comandos por você.

O que o sistema faz pelo seu canal:

- **Antes da live:** pesquisa o nicho, escreve título, descrição (~5.000
  caracteres) e tags, e te dá um **prompt pronto** para gerar a capa no ChatGPT
  ou no Gemini, com o mapa do dia (neve, deserto, Oriente Médio, floresta).
- **Com a live no ar:** aplica título, descrição, tags e capa na transmissão e
  confere se o YouTube gravou tudo certo.
- **Depois da live:** escolhe os melhores momentos, monta Shorts, cortes e uma
  gameplay, e agenda as publicações. Você só confere no dia seguinte.

> Feito e testado para **Arma Reforger**, jogando no **PC** (ou console).
> Outros jogos funcionam, mas a capa épica é pensada para Arma Reforger.

---

## Parte 1 — O que você precisa ter

1. **Um PC com Windows 10 ou 11** (Linux e Mac também servem; veja a parte 2).
2. **A conta Google dona do canal** do YouTube.
3. **Live liberada no canal.** Se você nunca fez live: no YouTube Studio clique
   em *Criar > Transmitir ao vivo*. Na primeira vez o YouTube pode pedir
   verificação por telefone e levar até 24 horas para liberar.
4. **OBS Studio** (grátis, https://obsproject.com) para transmitir do PC.
5. **Um agente de IA que roda comandos no seu PC**, um dos dois:
   - **Claude Code** (app do Claude para desktop, aba *Code*), ou
   - **Codex** (da OpenAI, ligado à sua conta do ChatGPT).

   O ChatGPT ou o Gemini comuns, no navegador, servem só para **gerar a imagem
   da capa**; eles não rodam o sistema.

## Parte 2 — Baixar e instalar (uma vez, ~15 minutos)

### 2.1 Baixar o projeto

Escolha um jeito:

- **Sem Git:** na página do projeto no GitHub, clique em **Code > Download ZIP**,
  extraia numa pasta fácil, por exemplo `C:\Users\<você>\YouTube-Automation-System`.
- **Com Git:** abra o PowerShell e rode:

  ```powershell
  git clone https://github.com/BertoRcsb/YouTube-Automation-System.git
  ```

### 2.2 Rodar o instalador

1. Abra a pasta do projeto no Explorador de Arquivos.
2. Clique na barra de endereço, digite `powershell` e aperte Enter (abre o
   PowerShell já nessa pasta).
3. Cole e aperte Enter:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\instalar_windows.ps1
   ```

O instalador baixa Git, Python 3.14, FFmpeg, yt-dlp e Node.js, prepara o
projeto e no fim mostra uma lista com ✓ e ✗. Os ✗ de configuração são normais
agora: a parte 3 resolve.

Se aparecer *"ainda não aparece no PATH"*, feche o PowerShell, abra de novo na
mesma pasta e rode o instalador outra vez.

**Linux, WSL ou Mac:** na pasta do projeto, rode `bash scripts/instalar_linux_mac.sh`.

## Parte 3 — Configurar com o agente (uma vez, ~15 minutos)

1. Abra o **Claude Code** (ou o **Codex**) **na pasta do projeto**.
2. Escreva: **`configurar`**
3. O agente faz algumas perguntas, uma por vez:
   - nome do canal;
   - onde você joga (**PC**, PS5, PS4 ou Xbox);
   - comunidade, clã ou servidor (opcional);
   - como quer a capa (veja a parte 5);
   - o que publicar depois da live (padrão: Shorts, cortes e gameplay);
   - a pasta onde o OBS grava as lives (opcional, mas deixa tudo mais rápido).

### 3.1 Conectar o Google e o YouTube

O agente abre os links e te acompanha. Faça logado na **conta dona do canal**:

1. **Criar um projeto** no Google Cloud (qualquer nome, ex.: `meu-canal-youtube`).
2. **Ativar a YouTube Data API v3** (botão *Ativar*).
3. **Ativar a YouTube Analytics API** (botão *Ativar*).
4. **Tela de consentimento:** *Começar* → nome do app (qualquer um) → seu e-mail
   → público **Externo** → concluir.
5. **Público-alvo:** clique em **Publicar app** e confirme (*Em produção*).
   Sem isso o login expira a cada 7 dias. Você **não** precisa pedir
   verificação ao Google: o app é só seu.
6. **Clientes:** *Criar cliente* → tipo **App para computador** → *Criar* →
   **Baixar JSON**.

Depois diga ao agente que baixou. Ele acha o arquivo na pasta Downloads e faz o
**login**: o navegador abre, você escolhe a conta do canal e permite.

> Vai aparecer **"O Google não verificou este app"**. É esperado: o app é o seu.
> Clique em **Avançado** → **Acessar (não seguro)** → **Continuar**.

No fim o agente mostra **"Conectado ao canal: <nome do seu canal>"**. Pronto.

Dados úteis: o Google não cobra nada por isso. A cota grátis da API (10.000
unidades por dia, mais 100 uploads por dia) sobra para a rotina diária.

## Parte 4 — A rotina de cada live

### Antes de abrir a live

1. Diga ao agente: **`preparar a live`** e conte o mapa e o cenário de hoje.
   Exemplo: *"preparar a live, hoje é Everon no inverno, defesa da base norte"*.
2. O agente mostra um bloco **COLE ESTE PROMPT NO CHATGPT OU NO GEMINI**.
   Copie, cole no ChatGPT (ou Gemini) e peça a imagem.
3. Salve a imagem gerada e diga: **`anexar thumbnail`** com o caminho do
   arquivo (no Windows: botão direito no arquivo > **Copiar como caminho** e
   cole na conversa). O sistema ajusta o tamanho
   sozinho para o padrão do YouTube (1280×720).

### Abrir a live

4. No **OBS**, comece a transmitir para o YouTube.
5. Com a live **já no ar**, diga: **`live ativa`**. O sistema aplica título,
   descrição, tags e capa na transmissão e confere que o YouTube gravou.

### Depois da live

6. Encerre a transmissão no OBS e diga: **`live finalizada`**.
   O sistema usa a gravação do OBS (ou baixa o vídeo da sua própria live),
   escolhe os melhores momentos e **prepara e agenda** os Shorts, cortes e a
   gameplay. Pode levar um tempo; deixe o PC ligado até terminar.

> Quer só preparar, sem agendar nada? Diga *"live finalizada, sem publicar"*.

## Parte 5 — A capa (thumbnail)

Escolha no `configurar` (e troque quando quiser dizendo *"quero mudar o modo da capa"*):

| Modo | Como funciona |
|---|---|
| **prompt_epico** (padrão) | Todo dia o sistema escreve um prompt novo: cena de guerra épica, tom sério, letras diferentes a cada dia, no clima do mapa (neve, deserto, Oriente Médio, floresta). Você cola no ChatGPT/Gemini. |
| **imagem_propria** | Você tem um desenho ou personagem próprio. O prompt diz para usar a **sua imagem como base** e adaptar cena, mapa e letras do dia. Anexe a sua imagem junto com o prompt no ChatGPT. |
| **fixa** | A mesma capa todo dia, anexada sozinha. |
| **ia_automatica** | Gera a imagem por API (precisa de chave paga do Gemini ou da OpenAI; veja a parte 8). |

O prompt de cada dia também fica salvo em
`storage/live_sessions/<sessão>/thumbnail-prompt.md`.

## Parte 6 — No dia seguinte (5 minutos)

1. Diga **`status`**: o agente resume o que foi agendado e se algo ficou pendente.
2. No **YouTube Studio > Conteúdo**, confira os vídeos agendados: título, capa
   e horário. Se não gostar de algo, mude ali mesmo.
3. O resultado pode trazer **tarefas do Studio** (por exemplo, *Vídeo
   relacionado* de cada Short). São cliques manuais que a API do YouTube não
   permite fazer; o agente diz exatamente onde.

## Parte 7 — Instagram (opcional)

Pule esta parte se não quiser. **Sem Instagram, tudo do YouTube funciona.**
Sem configurar, `live finalizada` só deixa os arquivos prontos para você postar
à mão em `storage/live_sessions/<sessão>/social/`.

Para publicar Reels automaticamente você precisa de: uma conta **profissional**
do Instagram ligada a uma Página do Facebook, e um app próprio no Meta for
Developers com permissão de publicar conteúdo. Com o ID da conta, o @ e o token
em mãos, diga ao agente *"configurar instagram"*. O token você guarda num
terminal (`secrets set META_INSTAGRAM_ACCESS_TOKEN`), nunca no chat. Detalhes
no [runbook das redes](shorts_autoposting_future.md).

## Parte 8 — Chaves de IA (opcional)

Nada é obrigatório. Sem chave, o sistema roda em modo local e a capa sai como
prompt para colar. Com chave, ele também escreve a copy da capa com IA e (no
modo `ia_automatica`) gera a imagem. Para guardar uma chave, num terminal na
pasta do projeto:

```powershell
.venv\Scripts\python.exe -m src.interfaces.cli.main secrets set gemini_api_key
```

(Troque `gemini_api_key` por `openai_api_key` ou `anthropic_api_key`.) Cole a
chave quando pedir; ela vai para o cofre do Windows, não para arquivo.

## Parte 9 — Problemas comuns

| Problema | O que fazer |
|---|---|
| `live ativa` diz que não achou a live | A live precisa estar **no ar**. Espere 1 minuto depois de começar no OBS e repita. |
| O login pede para entrar de novo depois de 7 dias | Faltou o passo 5 da parte 3.1 (**Publicar app**). Faça e diga *"configurar login"*. |
| "O Google não verificou este app" | Normal; é o seu app. *Avançado > Acessar*. |
| A capa foi recusada | Diga *"anexar thumbnail"* de novo com o arquivo; o sistema reajusta. Use PNG, JPEG ou WebP. |
| Faltou espaço no disco depois da live | O download do vídeo pede ~15 GB livres. Libere espaço ou configure a pasta de gravações do OBS. |
| Qualquer outra coisa | Diga ao agente o que apareceu na tela. Rode `configurar` para ver o que falta. |

## Cartão de frases

| Você diz | O que acontece |
|---|---|
| `configurar` | Mostra o que falta e te guia na configuração |
| `preparar a live` + mapa/cenário | Prepara título, descrição, tags e o prompt da capa |
| `anexar thumbnail` + arquivo | Ajusta e guarda a capa da live |
| `live ativa` ou `iniciar` | Aplica tudo na live que está no ar (`iniciar` confere antes e para se algo estiver errado) |
| `live finalizada` ou `finalizar` | Prepara e agenda Shorts, cortes e gameplay e deixa um resumo da live |
| `status` | Resume a sessão de hoje |
| `medir o canal` | Lê as métricas do canal (não muda nada) |

As frases que **escrevem no YouTube** são só `live ativa`, `iniciar`, `live finalizada`, `finalizar` e
`publicar`. O agente nunca as executa sem você dizer.
