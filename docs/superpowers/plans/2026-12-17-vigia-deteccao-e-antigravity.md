# VigIA — Detecção de CLIs e cota do Antigravity: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O VigIA passa a habilitar sozinho todo CLI de IA com credencial local e mostra a cota do Antigravity mesmo quando o `ai-usagebar` falha.

**Architecture:** `vigia_core.py` ganha `detect_providers()` (roda o detect local do `ai-usagebar` antes do `usage`) e um fallback de Antigravity que executa `agy usage --json` e injeta/atualiza a entrada no relatório. A interface Qt não muda: continua consumindo `provider_rows()`.

**Tech Stack:** Python 3.11+ (stdlib), unittest; Qt/PySide6 apenas nos testes de fumaça existentes.

**Spec:** `docs/superpowers/specs/2026-12-17-vigia-deteccao-e-antigravity-design.md`

## Global Constraints

- Sem dependências novas; Python 3.11+; Linux e Windows.
- Falha de detecção ou do `agy` nunca derruba o refresh.
- `VERSION = "2.5.6"`.
- Rótulos únicos do fallback: `Gemini weekly`, `Gemini 5h`, `Claude/GPT weekly`, `Claude/GPT 5h`.
- Provedores do dono: Claude, Codex, OpenCode Go, Antigravity, GitHub Copilot.

## Review Focus

- `agy usage --json` com `remaining_fraction` 0, 1, >1 ou bucket `disabled: true` não pode gerar percentual fora de 0–100 nem métrica inválida.
- `ai-usagebar` já pronto para Antigravity não deve disparar o `agy` (evita spawn desnecessário).
- `agy` ausente, sem login, lento ou com JSON inválido deve deixar o relatório intacto.
- `detect` falhando (binário ausente, timeout, rc≠0) não pode impedir `usage --json`.
- Detect seguido de usage deve usar o mesmo binário resolvido (inclusive `AI_USAGEBAR_BIN`).

---

### Task 1: Detecção automática de provedores no núcleo

**Files:**
- Modify: `vigia_core.py` (perto de `fetch_report`, ~linhas 831–842)
- Test: `tests/test_core.py` (`ProviderTests`)

**Interfaces:**
- Consumes: `installed_binary("ai-usagebar", override=...)`, `IS_WINDOWS`.
- Produces:
  - `detect_providers(binary: str | None = None, timeout: int = 10) -> list[str]`
  - `fetch_report(binary: str | None = None, timeout: int = 25) -> dict` (chama `detect_providers(binary)` antes de `usage --json`)

- [ ] **Step 1: Write the failing test**

Em `tests/test_core.py`, adicionar em `ProviderTests`:

```python
def test_detect_providers_enables_local_credentials(self):
    done = mock.Mock(returncode=0, stdout='{"enabled":["antigravity","copilot"]}', stderr="")
    with tempfile.NamedTemporaryFile() as binary, \
            mock.patch.object(core.subprocess, "run", return_value=done) as run:
        self.assertEqual(core.detect_providers(binary.name), ["antigravity", "copilot"])
        self.assertEqual(run.call_args.args[0], [binary.name, "detect", "--all", "--json"])

def test_detect_providers_failure_is_swallowed(self):
    with tempfile.NamedTemporaryFile() as binary, \
            mock.patch.object(core.subprocess, "run", side_effect=OSError("boom")):
        self.assertEqual(core.detect_providers(binary.name), [])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `~/.local/share/vigia/venv/bin/python -m unittest tests.test_core.ProviderTests.test_detect_providers_enables_local_credentials -v`
Expected: FAIL com `AttributeError: module 'vigia_core' has no attribute 'detect_providers'`

- [ ] **Step 3: Implement `detect_providers` e chamar em `fetch_report`**

`detect_providers` roda `[binary, "detect", "--all", "--json"]` com `capture_output=True, text=True, timeout=10` (e `creationflags=0x08000000` no Windows), devolve `report.get("enabled")` como lista de strings e retorna `[]` em `OSError`, `SubprocessError`, JSON inválido ou `returncode != 0`. Em `fetch_report`, após resolver `binary`, chamar `detect_providers(binary)` antes de `usage --json` e logar os habilitados quando houver.

- [ ] **Step 4: Run tests to verify they pass**

Run: `~/.local/share/vigia/venv/bin/python -m unittest tests.test_core.ProviderTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add vigia_core.py tests/test_core.py
git commit -m "feat(providers): auto-enable CLIs with local credentials before each fetch"
```

---

### Task 2: Fallback do Antigravity via `agy usage --json`

**Files:**
- Modify: `vigia_core.py` (mesma seção de provedores)
- Test: `tests/test_core.py` (`ProviderTests`)

**Interfaces:**
- Consumes: `quota_metrics`, `merge` via `dashboard_entries`; `IS_WINDOWS`, `HOME`.
- Produces:
  - `agy_binary(home: str | None = None) -> str | None`
  - `agy_usage(binary: str | None = None, timeout: int = 30) -> dict | None`
  - `antigravity_metrics(usage: dict) -> list[dict]`
  - `antigravity_entry(usage: dict) -> dict | None`
  - `add_antigravity_fallback(report: dict, usage: dict | None = None) -> dict` (usa `agy_usage()` quando `usage is None`)
  - `fetch_report` retorna `add_antigravity_fallback(report)`

- [ ] **Step 1: Write the failing tests**

```python
def test_antigravity_metrics_from_agy_usage(self):
    usage = {
        "status": "SUCCESS",
        "command": {"name": "usage", "data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.0849},
                {"id": "gemini-5h", "window": "5h", "remaining_fraction": 1.0},
                {"id": "off", "window": "5h", "remaining_fraction": 0.2, "disabled": True},
            ]},
            {"name": "Claude and GPT models", "buckets": [
                {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 1.0},
                {"id": "3p-5h", "window": "5h", "remaining_fraction": 2.0},
            ]},
        ]}},
    }
    metrics = core.antigravity_metrics(usage)
    self.assertEqual([(m["label"], m["percent"], m["value"]) for m in metrics], [
        ("Gemini weekly", 92, "92%"),
        ("Gemini 5h", 0, "0%"),
        ("Claude/GPT weekly", 0, "0%"),
        ("Claude/GPT 5h", 0, "0%"),
    ])

def test_antigravity_fallback_replaces_error_entry(self):
    report = {"entries": [
        {"id": "anthropic", "brand": "anthropic", "metrics": [{"label": "Session", "percent": 10}]},
        {"id": "antigravity", "brand": "antigravity", "status": "error", "metrics": []},
    ]}
    usage = {"status": "SUCCESS", "command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.0849}]}]}}}
    merged = core.add_antigravity_fallback(report, usage)
    self.assertEqual([e["id"] for e in merged["entries"]], ["anthropic", "antigravity"])
    self.assertEqual(merged["entries"][1]["status"], "ready")
    self.assertEqual(merged["entries"][1]["metrics"][0]["percent"], 92)
    rows = core.provider_rows(merged)
    self.assertEqual([r["name"] for r in rows], ["Claude", "Antigravity"])  # Claude display_name faltou? ver assert abaixo
```

Ajustar o sample do teste para `display_name: "Claude"` e `name: "Claude"` na entrada anthropic, ou conferir `rows[1]["value"] == "92%"` e `rows[1]["id"] == "antigravity"`.

```python
def test_antigravity_fallback_keeps_ready_entry(self):
    report = {"entries": [{"id": "antigravity", "brand": "antigravity", "status": "ready",
                           "metrics": [{"label": "Gemini", "percent": 40}]}]}
    with mock.patch.object(core, "agy_usage") as usage:
        self.assertIs(core.add_antigravity_fallback(report), report)
        usage.assert_not_called()

def test_agy_usage_command_and_failure(self):
    done = mock.Mock(returncode=0, stdout='{"status":"SUCCESS"}', stderr="")
    with mock.patch.object(core.subprocess, "run", return_value=done) as run:
        self.assertEqual(core.agy_usage("/x/agy"), {"status": "SUCCESS"})
        self.assertEqual(run.call_args.args[0], ["/x/agy", "--log-file", os.devnull, "usage", "--json"])
    with mock.patch.object(core.subprocess, "run", side_effect=OSError("missing")):
        self.assertIsNone(core.agy_usage("/x/agy"))

def test_fetch_report_detects_and_adds_antigravity(self):
    detect = mock.Mock(returncode=0, stdout='{"enabled":["antigravity"]}', stderr="")
    usage = mock.Mock(returncode=0, stdout=json.dumps({"entries": [
        {"id": "antigravity", "brand": "antigravity", "status": "error", "metrics": []}]}), stderr="")
    agy = {"status": "SUCCESS", "command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.1}]}]}}}
    with tempfile.NamedTemporaryFile() as binary, \
            mock.patch.object(core.subprocess, "run", side_effect=[detect, usage]) as run, \
            mock.patch.object(core, "agy_usage", return_value=agy):
        report = core.fetch_report(binary=binary.name)
    self.assertEqual([c.args[0][0] for c in run.call_args_list], [binary.name, binary.name])
    self.assertEqual(report["entries"][0]["metrics"][0]["percent"], 90)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `~/.local/share/vigia/venv/bin/python -m unittest tests.test_core.ProviderTests -v`
Expected: FAIL em `antigravity_metrics`/`add_antigravity_fallback`/`agy_usage` inexistentes.

- [ ] **Step 3: Implementar as funções**

- `agy_binary`: override `VIGIA_AGY_BIN`, senão `shutil.which("agy")`, senão `~/.local/bin/agy` (`.exe` no Windows), retornando só caminho executável.
- `agy_usage`: roda `[binary, "--log-file", os.devnull, "usage", "--json"]` com timeout 30, `capture_output`, `text`; devolve `json.loads(stdout)` ou `None` em qualquer falha/rc≠0/stdout vazio.
- `antigravity_metrics`: valida `usage.get("status") == "SUCCESS"`, percorre `command.data.groups[].buckets[]` ignorando `disabled: true`; `window == "weekly"` → `weekly`, `window == "5h"` → `5h`; prefixo `Claude/GPT` se o nome do grupo contiver `claude`/`gpt`, senão `Gemini`; percentual `max(0, min(100, round((1 - remaining_fraction) * 100)))`; ignora buckets sem `remaining_fraction` numérico ou janela desconhecida; inclui `reset_at` quando houver `reset_time`.
- `antigravity_entry`: retorna `None` sem métricas, senão entrada com `id`, `brand`, `name` `"antigravity"`, `display_name` `"Antigravity"`, `status` `"ready"`, `error: None`, `metrics`.
- `add_antigravity_fallback`: se já existir entrada de id/brand base `antigravity` com `status == "ready"` e `quota_metrics` não vazia, devolve o próprio `report` sem chamar `agy_usage`; senão obtém `usage` (parâmetro ou `agy_usage()`), monta a entrada e substitui a entrada existente (preservando posição) ou acrescenta ao fim; nunca altera o dict original (cópia rasa + nova lista `entries`).
- `fetch_report`: depois do `json.loads`, retornar `add_antigravity_fallback(report)`.

- [ ] **Step 4: Run full suite**

Run: `~/.local/share/vigia/venv/bin/python -m unittest discover -s tests -v`
Expected: todos os testes PASS (43+ novos).

- [ ] **Step 5: Commit**

```bash
git add vigia_core.py tests/test_core.py
git commit -m "feat(antigravity): read quota from agy usage when ai-usagebar has no metrics"
```

---

### Task 3: Versão, documentação e publicação local

**Files:**
- Modify: `vigia_core.py` (`VERSION = "2.5.6"`), `README.md`, `README.en.md`, `README.es.md`, `README.fr.md`, `README.de.md`, `docs/index.html` (nota de dados)
- Local: `~/.config/vigia/vigia.toml` (`max_providers = 5`), `~/.local/share/vigia/*`, `~/.local/share/vigia/bin/ai-usagebar`, `~/.config/ai-usagebar/config.toml`

- [ ] **Step 1: Atualizar VERSION e a seção de leitura de dados dos 5 READMEs**

Acrescentar à bullet de provedores que o VigIA roda `ai-usagebar detect --all` antes de cada leitura (habilitando CLIs com credencial local) e que, quando o `ai-usagebar` não traz métricas do Antigravity, o VigIA lê `agy usage --json`. No `docs/index.html`, ampliar a nota "Dados das cotas" com uma frase sobre detecção automática e fallback do Antigravity.

- [ ] **Step 2: Rodar a suíte completa e o smoke do launcher**

Run:
```bash
~/.local/share/vigia/venv/bin/python -m unittest discover -s tests -q
QT_QPA_PLATFORM=offscreen ~/.local/share/vigia/venv/bin/python vigia --version
```
Expected: `OK` e `VigIA 2.5.6`.

- [ ] **Step 3: Commitar docs/versão**

```bash
git add vigia_core.py README.md README.en.md README.es.md README.fr.md README.de.md docs/index.html docs/superpowers
git commit -m "docs: document provider auto-detection and Antigravity fallback; versão 2.5.6"
```

- [ ] **Step 4: Implantar no computador**

1. `git push origin main` (aprovado pelo dono; sem tag/release).
2. Rodar `./install.sh` no repo para copiar `vigia_core.py`, `vigia_qt.py`, `vigia`, icons/themes/assets para `~/.local/share/vigia`.
3. Atualizar o binário embutido com `~/.local/share/vigia/venv/bin/python -I -c '...ensure_usagebar(force=True)...'` (verifica sha256; espera 1.59.0).
4. Rodar `~/.local/share/vigia/bin/ai-usagebar detect --all --json` e conferir `enabled` com `copilot` e `antigravity`.
5. Editar `~/.config/vigia/vigia.toml`: `max_providers = 5`.
6. Reiniciar: `~/.local/bin/vigia --quit` e subir de novo `~/.local/bin/vigia --show` (ou pelo autostart).
7. Verificar via `core.fetch_report()` que `provider_rows` traz os 5 provedores e que Antigravity aparece com 92% (Gemini weekly) e 0% nas demais janelas.
