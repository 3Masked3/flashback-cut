# Flashback Cut

**[Guia de POV com destaques e envio entre computadores](plugins/flashback-cut/GUIA-POV.md).** A versão 1.1.0 cria cortes de câmera com TRACK_ENTITY usando o UUID do jogador e horários ou marcadores. A visão próxima dos olhos é aproximada e não ativa o HUD nativo.

[Plugin para Claude Code](https://code.claude.com/docs/en/plugins) que prepara edições do Flashback sem iniciar Minecraft. Roda localmente com Python 3.10+ e biblioteca padrão. Nenhuma gravação precisa ser publicada. O script não usa rede. Se usar Claude Code, os dados que o assistente lê, como marcadores, ficam sujeitos às configurações do Claude.

## Instalar

Dentro do Claude Code, execute um comando por vez e aceite a instalação do plugin se confiar na origem.

```text
/plugin marketplace add 3Masked3/flashback-cut
/plugin install flashback-cut@flashback-tools
/reload-plugins
```

Depois, experimente com uma gravação de pelo menos 15 segundos.

```text
/flashback-cut:edit "partida.zip" Crie uma cena do segundo 5 ao 15. Deixe os dois últimos segundos a 0,5x. Preserve o original e confira o resultado.
```

A ferramenta gera uma pasta com **dois arquivos vinculados**. Para usar a edição na instância desejada, copie o ZIP de `replays/` para `flashback/replays/` e o JSON de `editor_states/` para `flashback/editor_states/`. Mantenha o nome do JSON. Ele corresponde ao UUID interno da nova cópia. O ZIP sozinho não carrega as cenas.

## Edição sem Claude

Na raiz do repositório, use o interpretador Python disponível. No Windows, também funciona com `py -3` se o launcher estiver instalado.

```sh
python3 plugins/flashback-cut/scripts/cut.py inspect partida.zip
python3 plugins/flashback-cut/scripts/cut.py edit partida.zip plano.json --dry-run
python3 plugins/flashback-cut/scripts/cut.py edit partida.zip plano.json --out resultado
python3 plugins/flashback-cut/scripts/cut.py verify resultado/replays/cut-UUID.zip
```

Substitua `cut-UUID.zip` pelo nome retornado. O estado existente é lido automaticamente se o ZIP estiver em `replays/` com a pasta irmã `editor_states/`. Em outro lugar, acrescente `--state caminho/estado.json` para preservar edições anteriores. As cenas novas são acrescentadas e a primeira nova fica ativa. Sem estado de entrada, o programa não consegue recuperar edições externas ao ZIP.

Salve este exemplo como `plano.json`. O tempo é absoluto na gravação, com 20 ticks por segundo a 1x.

```json
{
  "name": "Chegada",
  "scenes": [{
    "name": "Aproximação",
    "start": 100, "end": 300,
    "speed": [
      {"tick": 100, "value": 1, "curve": "HOLD"},
      {"tick": 260, "value": 0.5},
      {"tick": 300, "value": 0.5}
    ]
  }]
}
```

O [plano completo](plugins/flashback-cut/example.json) inclui câmera, FOV, horário e marcador. Adapte posições ao mundo. Veja o [guia de edição](plugins/flashback-cut/skills/edit/SKILL.md) para curvas e parâmetros.

## Reaproveitar uma câmera do ReplayMod

```sh
python3 plugins/flashback-cut/scripts/cut.py import-camera origem.mcpr --timeline "Plano A" --plan poses.json
python3 plugins/flashback-cut/scripts/cut.py edit partida.zip poses.json --out resultado
```

Também aceita timelines.json. Omita --timeline se só houver uma trajetória. Use a mesma referência espacial e temporal nas duas gravações. Importa poses e aproxima o mapa de tempo com segmentos lineares arredondados a 50 ms. Sem mapa assume 1x desde zero. Curvas originais, espectador vinculado a entidades e efeitos de renderização não são transferidos. Pausas, reversões e colisões de ticks exigem tratamento manual. Não converte os pacotes do .mcpr nem executa a interface do ReplayMod.

## Limites e verificação

* Cada cena define um intervalo de exportação independente. **O ZIP mantém a gravação inteira**, inclusive dados fora dos cortes. Não use para anonimizar ou remover trechos privados.
* O script não renderiza MP4, não simula o mundo e não verifica colisões da câmera. Verifique a composição em um renderizador compatível antes da exportação final.
* Trabalha em fluxo com entradas ZIP armazenadas ou DEFLATE, até 128 GiB descompactados e 32 MiB por JSON. Use destino com suporte a hard links, como NTFS ou ext4, e espaço para uma cópia. O ZIP é recomprimido. Arquivos binários internos são copiados sem alterar o conteúdo.
* inspect confere metadados e lista de chunks. verify lê também todos os dados para conferir CRC. Nenhum dos dois valida os pacotes de jogo. Não abra projetos de fontes desconhecidas no jogo. Estados antigos podem referenciar arquivos externos, como áudio, que não são copiados.
* Testes locais com dados sintéticos via `python3 -m unittest discover -s tests -v`. Não homologado dentro do jogo.

Formato consultado em 14/12/2026 no [Flashback](https://github.com/Moulberry/Flashback/tree/d89ce9957ed4dfbeabadb3f192b0e37266475075/src/main/java/com/moulberry/flashback), especialmente record/FlashbackMeta, state/EditorStateManager e keyframe/impl. Importação baseada em [ReplayStudio](https://github.com/ReplayMod/ReplayStudio) e [ReplayMod](https://github.com/ReplayMod/ReplayMod). Projeto independente, sem vínculo com os autores desses mods, Mojang ou Anthropic.
