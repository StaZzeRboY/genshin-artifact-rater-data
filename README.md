# Genshin Artifact Rater – guide data

`data/guides.json` is rebuilt daily by GitHub Actions (`scripts/update.py`): for each character the target 4pc
artifact sets and the artifact main stats named in KQM's quick guides. Only names and stat keys are stored, not KQM's
text. KQM's front page "What's New" list decides which guides are re-read; every 30 days all guides are re-read.
The desktop app downloads this one file on start-up. If the parse looks broken the old file is kept.
