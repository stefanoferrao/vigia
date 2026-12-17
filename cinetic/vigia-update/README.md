# VigIA 2.5.7 update film — source

Filme de atualização do VigIA (21,47 s, 1920×1080, 60 fps, com som) feito com o
tratamento do [Cinetic Studio](https://github.com/Leonxlnx/cinetic) (v3):
imagem e som no mesmo projeto, tipografia Inter + HarfBuzz, motion em Skia e
mixagem medida em FFmpeg.

- Vídeo publicado: `../../docs/assets/vigia-2.5.7.mp4`
- Pôster: `../../docs/assets/vigia-2.5.7-poster.jpg`
- Créditos e licenças: `CREDITS.md`

## Reconstruir

Dependências: Python 3.13, FFmpeg/FFprobe com libx264/AAC, as bibliotecas
`numpy`, `scipy`, `skia-python`, `uharfbuzz` e o helper `lettering.py` do
Cinetic Studio em `~/.agents/skills/cinetic-studio/scripts` (o script o
importa de lá).

```bash
# trilha (CC BY 4.0 — ver CREDITS.md)
mkdir -p audio
curl -L -o audio/eunoia.mp3 '<URL em CREDITS.md>'

# 1288 quadros a 60 fps -> picture.mp4
python film.py --frames 0 1288 --out picture.mp4 --crf 17

# mixagem + loudness -15 LUFS + mux -> master.mp4
python audio_mix.py picture.mp4 master.mp4

# pôster (quadro em 5,9 s)
ffmpeg -y -ss 5.9 -i master.mp4 -frames:v 1 -vf scale=1280:-2 -q:v 3 poster.jpg
```

## Estrutura

- `film.py` — desenha cada quadro (cenas 1–5, pílula, menus, ilha, lockup).
- `audio_mix.py` — corte da trilha "Eunoia" (Nihilore) + sound design
  sintetizado no compasso dos eventos (95 BPM) e normalização em dois passes.
- `fonts/` — Inter Regular/Medium/SemiBold (OFL 1.1, ver `fonts/Inter-LICENSE.txt`).
- `audio/` — pasta ignorada pelo git; baixe `eunoia.mp3` antes de renderizar.

## Parâmetros do filme

- 1920×1080, 60 fps progressivo, 95 BPM, 34 tempos (1288 quadros = 21,467 s).
- Paleta do VigIA: `#08080c`, `#141418`, `#2a2a30`, `#e6e6ec`, `#8b93ff`,
  estados `#4cc38a` / `#f2bd34` / `#ff6b68`.
- Texto em português, uma linha central por cena; filme legível sem som.
- Falas visíveis: "Todas as suas cotas de IA." · "Até a cota do
  Antigravity." · "Escolha o que vigiar." · "Na pílula. Ou na ilha." ·
  lockup "VigIA — Todas as suas cotas de IA. Numa pílula."
