---
description: Troca a voz do Claude; sem nome, lista as vozes da sua conta
argument-hint: "[nome da voz, ex.: Bruno | padrao]"
allowed-tools: Bash(ermis-voz config:*), Bash(ermis-voz vozes:*), Bash(ermis-voz status:*)
---

Se veio um nome em `$ARGUMENTS`, rode `ermis-voz config --voz $ARGUMENTS` (`padrao` volta à voz padrão: rode
`ermis-voz config --voz ""`). Trocar a voz abre uma sessão nova na Voice API, na hora. Diga em uma frase qual ficou.

Sem nome, rode `ermis-voz vozes` e mostre a lista de forma curta. Se a pessoa descrever o que quer ("uma voz
feminina", "mais grave"), escolha a que melhor combina e troque.
