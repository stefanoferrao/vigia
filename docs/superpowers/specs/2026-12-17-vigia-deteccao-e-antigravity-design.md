# VigIA — detecção de CLIs logadas e cota do Antigravity

## Intenção

O VigIA deve mostrar a cota de toda IA CLI já logada na máquina, sem o dono
precisar editar configs. Hoje ele só exibe provedores que já estão habilitados
no `ai-usagebar`, e o Antigravity fica de fora: nesta máquina o binário
embutido do `ai-usagebar` está velho (1.48.1; atual 1.59.0) e, no Linux, o
`ai-usagebar` depende do `secret-tool` para ler o cofre — que não está
instalado. O `agy usage --json` funciona direto e informa a cota real.

## Objetivos

- Ligar automaticamente todo provedor com credencial local (`ai-usagebar
  detect --all --json`) antes de cada leitura.
- Ler a cota do Antigravity pelo `agy usage --json` quando o `ai-usagebar` não
  devolver métricas utilizáveis para ele.
- Mostrar os cinco provedores detectados nesta máquina: Claude, Codex,
  OpenCode Go, Antigravity e GitHub Copilot (via `gh`).
- Atualizar o `ai-usagebar` embutido para 1.59.0, reinstalar o VigIA local e
  enviar o commit ao `origin/main` (sem tag/release).

## Não-objetivos

- Não embarcar `secret-tool` nem mexer no cofre do sistema.
- Não integrar provedores que o `ai-usagebar` não conhece (ex.: Hermes/DSH).
- Não criar release nem tag.

## Restrições

- Python 3.11+, sem dependências novas; continua valendo em Linux e Windows.
- Falhas de detecção ou do `agy` nunca podem derrubar o refresh do VigIA.
- `VERSION` sobe para `2.5.6`.

## Abordagens consideradas

1. **Recomendada — detectar + fallback `agy`**: o VigIA roda
   `ai-usagebar detect --all --json` antes de `usage --json` e completa o
   Antigravity com `agy usage --json` quando a entrada vem ausente/em erro.
   Funciona sem `secret-tool` e em qualquer instalação que tenha o CLI `agy`.
2. **Só configs e binário**: atualizar o `ai-usagebar` e ligar os provedores à
   mão. Simples, mas o Antigravity continuaria quebrando sem `secret-tool` e
   uma reinstalação perderia o ajuste.
3. **Empacotar o `secret-tool`**: resolveria a leitura pelo próprio
   `ai-usagebar`, mas é específico de distro Linux e adiciona um binário
   externo ao projeto.

## Decisões

- `detect_providers()` roda `ai-usagebar detect --all --json` antes de cada
  `usage --json`; erros são registrados e ignorados.
- O fallback do Antigravity lê `command.data.groups` de `agy --log-file
  /dev/null usage --json`; `remaining_fraction` vira percentual usado
  (`round((1 - restante) * 100)`), com rótulos únicos: `Gemini weekly`,
  `Gemini 5h`, `Claude/GPT weekly`, `Claude/GPT 5h`.
- O fallback só substitui/insere a entrada `antigravity` quando o
  `ai-usagebar` não trouxe métricas com `status == "ready"`.
- No computador do dono: `max_providers = 5` no `vigia.toml` e
  `ai-usagebar detect --all` executado na implantação.
- Documentação: atualizar a seção de leitura de dados dos cinco READMEs e a
  nota de dados do site em português.
