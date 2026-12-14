# Hysj – Raycast-utvidelse

Fjernkontroll for Hysj.app via `hysj://`-deeplinks. Krever at Hysj.app er installert og kjører.

```sh
cd ~/.dotfiles/raycast/hysj
pnpm install
pnpm dev        # importerer utvidelsen i Raycast (Developer Mode)
```

| Kommando | Deeplink | Merknad |
|---|---|---|
| Start opptak | `hysj://record` | |
| Stopp opptak | `hysj://stop` | |
| Start/stopp opptak | `hysj://toggle` | |
| Start/stopp diktering | `hysj://dictate` | Håndfri: kjør én gang for å starte, igjen for å stoppe. Teksten settes inn i appen som er foran. `?action=start` / `stop` finnes også. |
| Åpne cue-prompter | `hysj://prompter` | |
| Transkriber valgt fil | `hysj://import?path=…` | Bruker filene som er valgt i Finder. |
| Legg til i ordliste | `hysj://vocabulary?add=…` | Tar ordet som argument. |
| Siste opptak | – | Liste med status, åpne transkripsjon, start transkribering. |
| Innstillinger | `hysj://settings` | `?tab=dictation`, `vocabulary`, `prompter`, `models`, `shortcut`, `log`. |

Hurtigtaster settes i Raycast-innstillinger → Extensions → Hysj → (kommando) → Record Hotkey.
Bruker du Raycast for opptak eller diktering, fjern samme hurtigtast i Hysj (Innstillinger →
Hurtigtast / Diktering → ✕) så de ikke kolliderer. Hold-for-å-snakke finnes bare med Hysj sin
egen dikteringstast; fra Raycast er diktering alltid håndfri.

`assets/icon.png` er Hysj sitt app-ikon (lages av `scripts/make-icon.py` i hysj-repoet).
