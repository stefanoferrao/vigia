# VigIA 2.5.12 update film — source

Filme de atualização do VigIA (17,15 s, 1920×1080, 60 fps, com som) feito com o
tratamento do [Cinetic Studio](https://github.com/Leonxlnx/cinetic) (v3):
imagem e som no mesmo projeto, tipografia Inter + HarfBuzz, motion em Skia e
mixagem medida em FFmpeg.

- Vídeo publicado: `../../docs/assets/vigia-2.5.12.mp4`
- Pôster: `../../docs/assets/vigia-2.5.12-poster.jpg`
- Créditos e licenças: `CREDITS.md`

## Reconstruir

Dependências: Python 3.13, FFmpeg/FFprobe com libx264/AAC, as bibliotecas
`numpy`, `scipy`, `skia-python` e `uharfbuzz` e o helper `lettering.py` do
Cinetic Studio em `~/.agents/skills/cinetic-studio/scripts` (o script o
importa de lá).

```bash
# trilha (CC BY 4.0 — ver CREDITS.md)
mkdir -p audio
curl -L -o audio/lore.mp3 '<URL em CREDITS.md>'

# 1029 quadros a 60 fps -> picture.mp4
python film.py --frames 0 1029 --out picture.mp4 --crf 17

# mixagem + loudness -15 LUFS + mux -> master.mp4
python audio_mix.py picture.mp4 master.mp4

# pôster (quadro em 1,8 s)
ffmpeg -y -ss 1.8 -i master.mp4 -frames:v 1 -vf scale=1280:-2 -q:v 3 poster.jpg
```

Para renderizar mais rápido, divida `--frames` em faixas (ex.: 0–172,
172–344, …), rode em paralelo e junte os trechos com o demuxer `concat` do
FFmpeg antes do `audio_mix.py`.

## Estrutura

- `film.py` — desenha cada quadro (argola em destaque, menu Aparência dos
  limites, três estilos, cartões de limite único, pílula completa com e sem
  porcentagens e lockup).
- `audio_mix.py` — corte da trilha "Lore" (Nihilore) + sound design
  sintetizado no compasso de 70 BPM e normalização em dois passes.
- `fonts/` — Inter Regular/Medium/SemiBold (OFL 1.1, ver `fonts/Inter-LICENSE.txt`).
- `audio/` — pasta ignorada pelo git; baixe `lore.mp3` antes de renderizar.

## Parâmetros do filme

- 1920×1080, 60 fps progressivo, 70 BPM, 20 tempos (1029 quadros = 17,150 s).
- Paleta do VigIA: `#08080c`, `#141418`, `#2a2a30`, `#e6e6ec`, `#8b93ff`,
  estados `#4cc38a` / `#f2bd34` / `#ff6b68`.
- Texto em português, uma linha central por cena; filme legível sem som.
- Falas visíveis: "Os dois limites, numa argola." · "Três desenhos. 5h e 7d
  juntos." · "Ou só um limite." · "Vale para todos os provedores." · "Ou
  esconda as porcentagens: ficam só as argolas e os ícones." · lockup
  "VigIA — Todas as suas cotas de IA. Numa pílula."
- Dados de exemplo (do relatório real): Claude 5h 14% / 7d 57%; Codex 5h 2% /
  7d 83%; Antigravity 5h 0% / 7d 92%; OpenCode Go 5h 0% / 7d 3%.
