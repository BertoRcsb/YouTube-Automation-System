# Ajustes do canal (palavras-chave, descrição e idioma já aplicados em 2026-12-06)

> Aplicado pela ordem `aplicar o canal` e conferido pela API. Falta só o que é pessoal ou manual: **país de residência** (Brasil, se quiser) e **trailer/vídeo em destaque** (seção 4). A versão que vale do texto é `config/knowledge/channel_profile.yaml`; as seções abaixo ficam como referência.

(Cabeçalho antigo:) Ajustes do canal para colar no Studio

Lido pela API em 2026-12-06: palavras-chave **vazias**, país **não definido**, idioma padrão do canal **inglês**, sem trailer. São quatro ajustes manuais, cerca de 5 minutos no total. Nada aqui é aplicado por código.

## 1. Palavras-chave do canal

Onde: YouTube Studio → Configurações → Canal → Informações básicas → Palavras-chave.

Cole a linha abaixo (394 de 500 caracteres no formato que o YouTube conta):

```
arma reforger ps5, arma reforger, arma reforger brasil, arma reforger pve, arma reforger gameplay, arma reforger ao vivo, simulador militar, milsim, jogos de guerra ps5, fps tático, simulação de guerra, servidor brasileiro, j4ckass, gameplay ps5, gameplay em português, arma reforger console, arma reforger crossplay, jogos de tiro realistas, arma reforger dicas, milsim brasil
```

Por que essa ordem: "arma reforger ps5" é o único termo que já traz busca para o canal (294 views em 90 dias); os seguintes são os termos do nicho medidos nos líderes e os do seu servidor. A ordem será revista com as notas do vidIQ depois de 13/12.

## 2. País e idioma

Onde: mesma tela (País de residência) e Configurações → Canal → Configurações avançadas, ou Personalização → Informações básicas (idioma).

- País de residência: **Brasil**.
- Idioma do canal: **Português (Brasil)**. Hoje está em inglês, o que atrapalha o YouTube a entender para quem recomendar.

## 3. Descrição do canal

Onde: Personalização → Informações básicas → Descrição. Já está pronta para a ordem `aplicar o canal` (veja `config/knowledge/channel_profile.yaml`, que é a versão que vale; o texto abaixo é só a leitura humana).

```
BertoRCSBPlays | Arma Reforger no PS5, milsim e guerra tática em português.

🎬 Dois vídeos novos por semana: as melhores histórias das nossas operações no servidor brasileiro J4CKASS, editadas do começo ao fim.
🔴 Lives de Arma Reforger PS5 todos os dias às 21h: captura de bases, resgates, sniper, veículos e combate combinado.
🎯 Um Short por dia com o melhor momento da live.

O servidor é o [BR] J4CKASS MISSIONS [PVE][CROSSPLAY]: console e PC jogando juntos contra a IA. Quer entrar? Procure por J4CKASS no navegador de servidores e chega no chat da live.

Inscreva-se e ative o sino para acompanhar as próximas operações.

#armareforger #armareforgerps5 #milsim
```

O que mudou em relação à atual: entra a cadência (dois vídeos por semana, lives às 21h, Short diário), sem dia fixo no texto para não ficar desatualizado e o convite para o servidor. Saiu Gran Turismo 7, porque 195 dos últimos 200 vídeos são de Arma Reforger; recoloque se voltar a jogar.

## 4. Trailer e vídeo em destaque

Onde: Personalização → Página inicial.

- Trailer para quem não é inscrito: o primeiro vídeo da semana, quando sair. Até lá, o Short "PEGUEI ELE DEITADO NA GRAMA!" (o mais visto dos últimos 90 dias).
- Vídeo em destaque para inscritos: o vídeo da semana mais recente.

## Conferência

Depois de colar, peça "confere o canal" na sessão: eu leio as palavras-chave, o país e o idioma pela API (somente leitura) e confirmo.
