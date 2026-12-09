# Reaproveitar Shorts no Instagram e TikTok

No chat do projeto, diga **`publicar nas redes`**. O assistente seleciona o
lote, adapta o pacote e usa a CLI. A primeira ordem agenda um Short nos dois
perfis. Depois do piloto confirmado, os pendentes são distribuídos em dias
diferentes, um por dia em cada perfil.

## Configuração inicial

1. Crie apps próprios da conta gamer pessoal no Meta e TikTok. Não conecte
   organização, e-mail, perfil ou projeto corporativo.
2. Cadastre `META_INSTAGRAM_ACCESS_TOKEN` e `TIKTOK_ACCESS_TOKEN` no
   `SecretProvider`.
3. Configure `SOCIAL_OWNER_EMAIL=seu-email-de-games@exemplo.com`,
   `SOCIAL_INSTAGRAM_ID`, `SOCIAL_INSTAGRAM_HANDLE`, `SOCIAL_TIKTOK_ID`,
   `SOCIAL_TIKTOK_HANDLE` e `SOCIAL_DELIVERY_BUCKET`.
4. Crie o bucket exclusivamente no projeto pessoal `<seu-projeto-gcp>` e
   mantenha-o privado. O Instagram recebe URL assinada de 24 horas, nunca um
   objeto público. Após a auditoria do TikTok, configure
   `TIKTOK_PUBLIC_PUBLISHING_AUDITED=true`.

## Operação da CLI pelo assistente

Use `.venv/bin/python -m src.interfaces.cli.main daily 'listar shorts para redes'`.
A lista deriva de readbacks locais e da publicação pública atual no YouTube.
Selecione os arquivos com mídia disponível, reveja o clipe inteiro, confirme
as licenças e registre o motivo editorial. Use a retenção e os outros dados
disponíveis nas mesmas janelas. Para cada rede, revise a abertura, a capa e a
legenda em português. Consulte as publicações anteriores para evitar repetir
Shorts e use uma chamada para ação que incentive o crescimento no perfil.

Exemplo do documento local de revisão, com dados ilustrativos:

```json
{
  "timing": {
    "instagram": {"hour": "19:00", "evidence": "Atividade dos seguidores, Instagram Insights"}
  },
  "items": [
    {
      "video_id": "ID_DO_SHORT",
      "reviewed_sha256": "HASH_DO_RENDER_LISTADO",
      "audio_authorized": true,
      "scene": "humor em equipe",
      "reason": "A reação do squad explica a cena logo no início.",
      "instagram": {"caption": "Texto revisado para Reels", "cover_ms": 1500},
      "tiktok": {"caption": "Texto revisado para TikTok", "cover_ms": 1000}
    }
  ]
}
```

`cover_ms` é relativo à versão final. Cada variante aceita `start_seconds`
e `end_seconds` opcionais para aparar a abertura ou o final. Sem dados de
atividade do perfil, o calendário usa 19h no Instagram e 20h no TikTok,
horário de Brasília.

Execute `daily 'publicar nas redes'`. A revisão é gerada automaticamente dos
Shorts próprios já publicados. `--social-review arquivo.json` é opcional para
substituir texto ou horário de um lote. O estado fica em
`storage/social_shorts/`, e o serviço Docker `social-scheduler` processa itens
vencidos a cada cinco minutos. `SCHEDULED` é uma fila local, `PUBLISHED`
exige link de destino e `UNCERTAIN` nunca é reenviado automaticamente.

## Medição

Execute `daily 'medir redes'` periodicamente. Para capturar as janelas de
24 h, 7 d e 28 d, use essa mesma ordem no agendador local a cada seis horas
enquanto houver posts em acompanhamento. O horário de atualização da fonte
define a idade real da leitura. Cada checkpoint aceita dados até 36 horas
depois do alvo para acomodar a atualização diária. Uma coleta fora da janela
fica ausente.

Para complementar com o painel nativo, passe `--social-review arquivo.json`
com `items` contendo `url`, `observed_at` em ISO com fuso, e `metrics`.
`completion_rate` usa porcentagem de 0 a 100 e `averageTimeWatched` usa
segundos. Os campos `views`, `reach`, `shares`, `saves` e `follows` usam
contagens. Só registre seguidores atribuídos ao post.

Compare compartilhamentos por mil alcançados no Instagram e conclusão no
TikTok, em coortes de idade, duração e cena próximas. Teste uma alteração por
vez. Aplique uma mudança como padrão quando houver ganho repetido de pelo
menos 10% sem queda crítica superior a 5%. Use as demais leituras como apoio
e mantenha casos sem dados fora do cálculo.

## Lote de Reels com os melhores Shorts (spec 010)

Fluxo temporário, separado do normal, para publicar no Instagram os Shorts que já estão
públicos no canal sem esperar a equalização com o Short do dia. Quando os dois saírem no
mesmo dia, volte a usar só `publicar nas redes`.

1. `daily 'preparar lote nas redes' [--quantidade N]`: ranqueia por views (Analytics),
   baixa para `storage/social_shorts/backfill/` e grava `registry.json` e
   `review-draft.json`. Não escreve em nenhuma rede.
2. Revise cada clipe por quadros: cena, áudio próprio, o trecho (no máximo
   `instagram_max_seconds` sem bucket, via `start_seconds`/`end_seconds`) e a legenda com
   SEO (gancho na primeira linha, termos do nicho, servidor, convite para seguir e até 5
   hashtags minúsculas). Preencha `scene`, `reason`, `caption` e ponha
   `audio_authorized: true` só nos aprovados.
3. `daily 'publicar lote nas redes' --social-review review.json`: grava o
   `READY_FOR_REVIEW` e agenda 2 Reels por dia (`social_backfill.times`).
4. O `social-scheduler` (ou `daily 'publicar nas redes'` a cada 5 minutos) publica no
   horário e confirma com o link do Reel. O agendador precisa enxergar o token do Instagram
   no keyring e o `.env`.

O lote ocupa os horários, então o `publicar nas redes` normal não agenda um Reel novo
enquanto o lote estiver na fila (a trava semanal do fluxo normal conta os dias ocupados).
O envio direto à Meta não exige bucket para o Instagram; o bucket é opcional.
