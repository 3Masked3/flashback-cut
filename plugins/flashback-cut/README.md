# Flashback Cut

**[Guia de POV com destaques e envio entre computadores](GUIA-POV.md).** A versão 1.1.0 cria cortes de câmera com TRACK_ENTITY usando o UUID do jogador e horários ou marcadores. A visão próxima dos olhos é aproximada e não ativa o HUD nativo.

Use `/flashback-cut:edit "partida.zip" crie uma cena de 0 a 5 segundos` no Claude Code. Requer Python 3.10+. A ferramenta gera um novo ZIP e o JSON do editor. Mantenha os dois juntos na estrutura flashback/replays e flashback/editor_states. O ZIP preserva toda a gravação. Não renderiza vídeo.

Veja o [guia](skills/edit/SKILL.md), o [exemplo](example.json) e a [documentação](https://github.com/3Masked3/flashback-cut).

/plugin install flashback-cut --marketplace 3Masked3/flashback-cut
