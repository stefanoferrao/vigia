# VigIA — aparência opcional de limites em anel (5h + semanal)

## Intenção

O `ai-usagebar` já entrega duas janelas para vários provedores (ex.: Codex 5h e
Codex weekly; Claude Session 5h e Weekly 7d; OpenCode Go Rolling 5h e Weekly 7d),
mas a pílula do VigIA mostrava só um limite por provedor. O dono quer uma
aparência opcional inspirada no app desktop do Codex: representação circular à
esquerda e, à direita, as porcentagens empilhadas — 5h em cima, semanal embaixo.

## Objetivos

- Oferecer três desenhos de dois limites ao mesmo tempo: anel duplo concêntrico
  (externo = 5h, interno = semanal), anel dividido no mesmo círculo (arco semanal
  mais longo, 190°; arco de 5h mais curto, 146°; 12° de vão em cada lado) e dois
  anéis lado a lado (esquerdo = 5h, direito = 7d).
- Oferecer também opções de um limite só (anel 5h, anel 7d) e o clássico.
- Permitir esconder as porcentagens (`ring_percentages = false`), deixando só as
  argolas com o ícone do provedor no centro.
- Valer para todos os provedores que reportem as duas janelas; quem não tem o par
  continua no visual clássico.
- Menu organizado: submenu **Aparência dos limites** com seções **Um limite** e
  **Dois limites (5h + semanal)**, em grupo exclusivo; a escolha é global e
  persiste em `limit_style` (`classic` padrão).

## Não-objetivos

- Não substitui as escolhas por provedor de *O que vigiar* no modo clássico.
- Não exige mudança no `ai-usagebar` nem no formato de dados.

## Decisões

- `vigia_core.provider_rows(..., style=)` resolve o estilo por linha: pares por
  `window_secs` (18000 → 5h, 604800 → semanal) ou rótulo; com múltiplos pares
  (Antigravity), prefere o rótulo base escolhido em *O que vigiar* e depois o de
  maior uso. Sem par numérico, cai no clássico.
- `RingReading` desenha arcos com traço arredondado, trilha no `divider` do tema
  e cor de cada limite pelas regras atuais (`brand` = realce; `alert` = estado).
  O ícone do provedor fica no centro da(s) argola(s) (no estilo de dois anéis,
  em cada anel) e não ocupa mais espaço fora delas.
- Movimento com o vocabulário do Cinetic: `ease_out` cúbico no preenchimento
  (420 ms), revelação com leve overshoot, brilho suave no hover/mudança e pulso
  de opacidade quando crítico, sem animar além do padrão do app.
- Texto à direita em duas linhas tabulares: `5h`/`7d` + porcentagem, alinhadas à
  direita; dica (tooltip) traz os rótulos completos. O ícone é desenhado com
  paridade de pixels com o diâmetro da argola para ficar exatamente centralizado.
- Rótulos de janela vindos em inglês do `ai-usagebar` são traduzidos só na
  exibição do menu e das dicas ("Weekly (7d)" → "Semanal (7d)"); o config guarda
  o rótulo original e **Vigiar este CLI** saiu de *O que vigiar* (desativação
  fica no menu **Itens**).

## Testes

- `tests/test_core.py`: configuração/sanitização, janela/pareamento e linhas em
  cada estilo com fallback.
- `tests/test_qt_shell.py`: render offscreen de todos os estilos, ordem 5h em
  cima / semanal embaixo.
