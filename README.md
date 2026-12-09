# Lingua Lab

A native desktop language study suite for Linux, Windows and macOS. It opens in its own Tk window, not a browser. Offline practice, the reader, the conjugation trainer and the companion server need no model. Local AI, neural speech, subtitles and transcription are optional and named when absent.

**Version 0.3.1** is the nine-phase upgrade of the v0.2 desktop tutor: a package split that keeps the native window, versioned JSON decks, SQLite with FSRS/SM-2, offline dictionaries and frequency badges, a phoneme and waveform layer, hands-free drills, a conjugation trainer, i+1 stories, an immersion reader, subtitle sentence mining, and an opt-in phone companion server.

## Screenshots

No up-to-date screenshot is checked in. This machine runs a Wayland session where `ffmpeg -f x11grab` records black frames, the GNOME Shell screenshot API answers `AccessDenied`, and the screenshot portal request was cancelled. The v0.1 `docs/spanish-flashcard.jpg` was removed because it showed the old three-tab window.

To capture a current view, run the app from a checkout and use your desktop tool: **07 Reader** with coloured words, **08 Media** with a subtitle list, **05 Conjugation**, or **03 Progress**. See the views in the release notes; all are live Tk views.

## What you can do

| Area | What it does | Optional dependency |
| --- | --- | --- |
| Conversation | Chat at your CEFR level; role-play and writing correction use a schema-validated reply. | Local LLM |
| Offline practice | Flashcards, cloze, dictation, audio and spoken answers on 12 starter languages. | None |
| Review | FSRS in the pip install, SM-2 fallback; Again, Hard, Good, Easy. | `fsrs` |
| Lookup | Offline dictionary, frequency badge, grammar, status toggle, Add to Deck. | Dictionary packs |
| Conjugation | 23 verbs, tense/mood, pronoun and regular/irregular filters. | None |
| i+1 stories | ~90% known words plus weak cards; a labelled offline passage without a model. | Local LLM |
| Reader | `.txt`, `.epub`, pasted text, known-word colours, comprehension meter. | None |
| Media | Local video/audio plus `.srt`/`.vtt`, line loop, clip audio and frame, transcript. | ffmpeg, yt-dlp, Whisper |
| Speech | Piper/Kokoro/system TTS, faster-whisper STT, phoneme match, waveform and pitch. | `speech` extra |
| Hands-free | Prompt, energy VAD, reply, verbal feedback, advance. | TTS + STT |
| Phone review | Dark review page served from the desktop database with a PIN. | `companion` extra |

Spanish (Latin America) is the default. All twelve starter languages work offline.

## Install

### Ubuntu / Debian (recommended)

1. Download `lingua-lab_<version>_all.deb` and `SHA256SUMS.txt` from the latest release.
2. Check the file before you install it:

   ```bash
   cd ~/Downloads
   sha256sum --check SHA256SUMS.txt
   dpkg-deb --info lingua-lab_*.deb
   sudo apt install "$PWD"/lingua-lab_*.deb
   ```

   Use the absolute path: `apt` resolves a bare filename as a package name. The package depends on `python3` and `python3-tk`. It recommends `ffmpeg`, `espeak-ng`, `python3-fastapi` and `python3-uvicorn`; without them the matching features explain what is missing.

3. Open **Lingua Lab** from the app menu.

`lingua-lab-shortcut` writes one user desktop file and is safe to repeat. It exits with status 2 when the app is not installed. To uninstall without removing progress: `sudo apt remove lingua-lab`.

### Source install (all platforms)

Needs Python 3.10+ with Tk. There is no build step.

```bash
git clone https://github.com/tbwcheatwood-hue/Lingua-Lab.git
cd Lingua-Lab
python3 lingua_lab.py
```

- **Linux:** `./Launch-Lingua-Lab.sh`
- **Windows:** open `Launch-Lingua-Lab.cmd`, or run `py -3 lingua_lab.py`
- **macOS:** open `Launch-Lingua-Lab.command`, or run `python3 lingua_lab.py`

The launchers change into their own folder, so spaces in the path are safe. On macOS, run `chmod +x Launch-Lingua-Lab.command` if extraction lost the executable bit.

Install extras for the features you want. Use a virtual environment so the system Python stays untouched. The brackets must be quoted in most shells:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e ".[speech,media,companion,anki,dev]"
```

| Extra | Packages | Enables |
| --- | --- | --- |
| `core` | `fsrs` | Default: Tk, SQLite, decks, FSRS |
| `speech` | `faster-whisper`, `piper-tts`, `kokoro`, `soundfile`, `silero-vad` | Local TTS/STT, hands-free VAD |
| `media` | `yt-dlp`, `ebooklib` (EPUB also works without it) | URL import helper |
| `companion` | `fastapi`, `uvicorn` | Phone review server |
| `anki` | `zstandard` | Newer compressed Anki archives |
| `dev` | `pytest`, `ruff`, `build`, `httpx` | Tests and packaging |

`tts`, `stt` and `ai-speech` stay as narrower aliases. ffmpeg/ffplay and `espeak-ng` are OS packages, not pip packages. Piper and whisper.cpp use model files you choose. faster-whisper and Kokoro can download a model on first use unless you point them at a local model. Setup and licences are in [docs/SETUP.md](docs/SETUP.md).

## Practice

Pick a language and CEFR level (A1–C2). **01 AI tutor** offers conversation, guided role-play and writing correction. Use **Other language…** for a language that is not bundled; the tutor supports it, offline decks do not.

**02 Offline practice** has flashcards and multiple-choice quizzes for Spanish (Latin America), French, German, Italian, Brazilian Portuguese, Japanese, Korean, Mandarin (Simplified), Dutch, Swedish, Turkish and Polish. Reviews prioritise due cards. After **Reveal translation**, choose **Again**, **Hard**, **Good** or **Easy**; the scheduler uses that answer. FSRS runs when `fsrs` is installed, otherwise the built-in SM-2 runs and the tab names the active scheduler.

**Drills** next to the topic:

- **Flashcards** — audio, frequency badge, clickable sentence, lookup.
- **Cloze** — the last part is blanked; accents are checked, but a missing accent is accepted with a note when it cannot change meaning.
- **Dictation** — listening prompt; type the answer (or say it with **M**).
- **Hands-free** — a screen-free loop: prompt, speech detection, your reply, brief spoken feedback, next card. Energy VAD runs without packages; `silero-vad` is an optional confirmation.

Every answer normalises whitespace, Unicode and punctuation and accepts the alternatives stored on the card. When a missing accent is accepted, the standard spelling is shown.

### Conjugation trainer (**05**)

Type the form for the selected tense or mood, pronoun and verb pattern. **Enter** checks. The filter covers the present, preterite, imperfect and present subjunctive, with 23 common verbs including irregulars. Accents are required, because `hablo`, `hablé` and `hable` are different forms. The score counts correct answers in the current run.

## Keyboard

Shortcuts work only when a text field does not have focus, so typing never triggers them. Every shortcut has a button.

| Key | Action |
| --- | --- |
| Space | Reveal the flashcard |
| 1, 2, 3, 4 | Again, Hard, Good, Easy |
| R | Replay the phrase or last tutor reply |
| S | Replay at 0.75× |
| M | Start or stop push-to-talk |
| L | Look up the selection or current phrase |
| Esc | Stop speech or recording, cancel a request, return |

## Lookup, dictionaries and frequency

Every word in a revealed card, example sentence, story and reader text can open the lookup: select it and press **L**, or double-click. The lookup window runs beside the lesson and shows:

- offline definitions, part of speech and grammar notes;
- a frequency tier — **Top 1k**, **Top 5k**, **Top 10k** or **Rare**;
- an unknown/learning/known toggle that writes to SQLite;
- **Add to Deck**, which creates an imported card with the sentence and word.

Offline packs load from your user data folders. Nothing is downloaded. Supported formats:

- Yomitan/simple JSON word lists (`.json`);
- StarDict (`.ifo`, `.idx`, `.dict`, optional `.idx.gz`);
- SQLite term banks with `word`/`definition` tables (`.db`, `.sqlite`);
- frequency lists as one word per line or a JSON list (`.txt`, `.json`).

Use **04 Connection → Offline dictionary and frequency** to choose folders, reload packs and see every file that loaded or failed. The app starts with an empty index and says so; it never falls back to a hidden online dictionary. Frequency lists are matched by language code and tag the study card, reader words and lookup.

## i+1 stories (**06**)

The story view collects your **known** words and the weakest or most-lapsed cards, picks a few targets, and asks the local model for a short story near 90% known vocabulary plus about 10% targets. The story is rendered as clickable text with **Play**, **Stop** and lookup.

Without a model, **Generate story** builds a labelled offline passage from your own cards — it is not presented as a generated story. No network call is made and the note says so. Story transcripts are not saved to disk.

## Immersion reader (**07**)

**Import file…** accepts `.txt` and `.epub`; **Paste text…** saves an article. EPUB chapters are parsed with the standard library, so `ebooklib` is optional. Each text opens at its saved chapter and line.

- Every token is coloured by its SQLite status: unknown, learning or known.
- The meter shows known-word comprehension for this text, unique words, and updates when you change a word.
- Click a word to open the lookup; a status change refreshes the colours.
- **Refresh highlighting** after reviews; **Delete** removes one text only.

Position is saved as chapter and line in the `texts` table, so a long book resumes where you stopped.

## Media and subtitle mining (**08**)

Open a local video or audio file. Matching `.srt`/`.vtt` is found automatically, or load it with **Load subtitles…**; a second translation track can be merged. Supported media are handled by `ffplay`, so video opens in its own window, not inside the Tk frame.

- Click a line to preview its time, native text, translation and frame.
- **Play line** seeks to the cue; **Loop line** repeats it; **Stop** ends playback.
- **Clip to deck** uses `ffmpeg` to cut the cue audio and, for video, one frame. The sentence, translation, audio path and image path are saved to the Imported deck.
- **Transcribe audio** runs faster-whisper in a background job and replaces the list with time-synced cues. **Save transcript to Reader** adds it as a text you can read with known-word colours.
- **Import URL…** uses `yt-dlp` when installed. A missing ffmpeg, ffplay, yt-dlp or Whisper is a message, not a crash.

## Connect a model

1. **LM Studio:** load a multilingual chat model, start the local server (default `http://127.0.0.1:1234`).
2. **Ollama:** `ollama serve` with a chat model (default `http://127.0.0.1:11434`).
3. **OpenAI-compatible:** any local server with `/v1/models` and `/v1/chat/completions` (for example llama.cpp on `http://127.0.0.1:8080`). The token is optional and stays in memory.
4. In **04 Connection**, choose the provider, **Refresh models**, pick a model, then **Test connection**. It reports server reachability and model selection separately. A model ID can be typed when discovery is unavailable.

Role-play, correction, stories and lookup ask for a JSON schema and validate the reply; plain text still displays. Cloud model tags are rejected. The app has no telemetry and logs no transcripts. Tokens and transcripts are never written to disk.

## Speech and pronunciation

Piper, Kokoro or a system `espeak-ng` voice provides local TTS with 1.0×/0.75× playback and a bounded disk cache. faster-whisper or whisper.cpp provides local STT. Select engines, model paths and the input device in **04 Connection → Speech**. The app never uploads audio.

- **Hear it** / **Replay** (R), **Slow** (S), **Speak it** (M).
- The comparison shows the recognizer's text and the words that differ. That is a transcription match, not a pronunciation grade.
- **Phoneme details** compares the `espeak-ng --ipa` phonemes of the reference and your speech and reports which phonemes matched, with a word-diff fallback when espeak-ng is absent.
- **Waveform / pitch** draws the reference and your recording with pitch overlay, for shadowing.
- **Clear audio cache** removes generated files. Missing engines are named in the Speech lines.

## Companion server (optional)

The phone page lets you review due cards while the desktop stays open. In **04 Connection → Companion server**:

1. Enter a host and port. `127.0.0.1` is loopback only; use your LAN or Tailscale IP (or `0.0.0.0`) to reach it from another device.
2. Click **Generate** for a 6-digit PIN, or type one of at least 6 characters. The PIN is kept in memory, not written to the database.
3. Click **Start server**. The app prints `http://host:port/`; open it on the phone, enter the PIN and review.

The server has no index page assets and no CDN: mobile HTML, CSS and JavaScript are inline. Requests go to `/api/status`, `/api/due`, `/api/review` and `/api/audio/<id>` and require `Authorization: Bearer <PIN>` or `?token=<PIN>` for audio. Each thread uses its own SQLite connection; a process-wide lock serialises transactions, and WAL lets reads continue during a write. A phone review and a desktop review can therefore run at the same time without joining each other's transaction. Press **Stop** to end the thread; closing the window does that too.

There is no HTTPS. Use it only on a trusted network or over Tailscale. The PIN protects the API but the traffic is plain HTTP; the server never exposes the backup, settings or files outside the media folder. The desktop package recommends FastAPI and uvicorn; without them, the start action explains the install and the rest of the app keeps working.

## Data

Study data is SQLite in your user data folder:

- Linux: `~/.local/share/LinguaLab/lingua_lab.db`
- macOS: `~/Library/Application Support/LinguaLab/lingua_lab.db`
- Windows: `%LOCALAPPDATA%\LinguaLab\lingua_lab.db`

The database holds card state, review events with scheduler version and source, quiz scores, streaks, settings, known-word status, imported texts and media records. Reviews write the event and the new state in one transaction. Every thread gets its own SQLite connection, and a process-wide lock keeps transactions from overlapping; WAL readers see the last committed state. Schema version 2 adds `word_status`, `texts`, `media` and audio/image paths on imported cards; the v1 migration runs on startup.

- Dictionary packs: `dictionaries/` under the same data folder (or choose another folder).
- Frequency lists: `frequency/`.
- Cached audio and media: `media/` (generated audio is bounded and can be cleared).
- Backups: **04 Connection → Your data** writes a SHA-256-checked zip; restore verifies it and keeps a pre-restore copy.

**Upgrading from v0.1:** the first start imports `progress.json`, keeps the original, and writes a backup. Schedules, scores and preferences are kept; no review history is invented.

## Import and export

**Import cards** accepts CSV with column mapping and Anki `.apkg`, with a preview that counts valid, duplicate and invalid rows. Choose **Skip duplicates** or **Merge**; accepted rows commit in one transaction. Anki archives are read without extraction, with capped counts and paths, and HTML is reduced to text. Newer zstd archives need `.[anki]`.

Export the current deck as versioned JSON, or progress as JSON/CSV, from **Connection → Your data**. JSON decks use the same format as `decks/*.json`.

## Troubleshooting

- **No offline definitions:** confirm the pack folder in Connection and click **Reload packs**. An empty index is shown as empty; there is no online lookup fallback.
- **No models listed:** start the provider server, check the port and that a chat model is loaded.
- **A model is listed but silent:** use a chat/instruct model, not an embedding model; the first load is slow.
- **No audio or phoneme details:** install `espeak-ng` for phonemes, ffmpeg/ffplay for media, and the `speech` extra for TTS/STT. The UI names each missing tool.
- **Phone page cannot connect:** use the desktop's LAN address, not `127.0.0.1`, allow the port through the local firewall, and check that both devices are on the same trusted network.
- **Boxes instead of characters:** install a font for the writing system and restart.
- **Shortcut does nothing:** run `lingua-lab-shortcut` again; allow launching from the right-click menu if the desktop asks.

## File guide

| Path | Purpose |
| --- | --- |
| `lingua_lab.py` | Thin entry point |
| `core/` | Decks and JSON loader, SQLite schema/migrations, FSRS/SM-2, study session, dictionary, frequency, conjugation, reader import, exchange, backups, legacy import |
| `decks/` | Versioned starter decks with stable card IDs |
| `engine/` | Provider adapters, prompts, speech, phoneme scorer, VAD, story builder, media/subtitles, bounded HTTP |
| `ui/` | Window and tabs, study views, lookup, waveform view, hands-free dialog, conjugation, stories, reader, media, progress, shortcuts |
| `server/` | `api.py` without a web framework (auth, due cards, review, audio, stats) and `app.py` (FastAPI routes, mobile HTML, uvicorn thread) |
| `engines.py`, `lessons.py` | Compatibility shims for the v0.1 import paths |
| `tests/` | pytest suite for scheduling, storage, decks, dictionaries, frequency, conjugation, stories, speech, pronunciation, VAD, reader, media, server and the window |
| `test_lingua.py` | Compatibility checks for v0.1 imports, both API protocols and the native window |
| `packaging/` | Debian builder, desktop entry, icon, shortcut and verifier |
| `.github/workflows/ci.yml` | Linux, Windows and macOS test matrix plus a Debian package job |
| `.github/workflows/release.yml` | Tag-triggered tests, build, verify and upload |

## Test and build

```bash
python3 -m pytest
sh packaging/build-deb.sh
sh packaging/verify-deb.sh dist/lingua-lab_*_all.deb
```

Window tests need a display; CI uses `xvfb-run` on Linux and `LINGUA_GUI_TEST=1` on Windows and macOS.

### Results for this release

Verified on the build machine (Linux, Python 3.14.4, Tk 8.6, Wayland session with `DISPLAY=:0`):

- **`python -m pytest` — 187 passed, 1 skipped** in 54.0 s. The skip is the deliberate “fsrs is installed” case in `tests/test_scheduler.py`; the SM-2 fallback path is covered by the Debian package, which does not install fsrs.
- New coverage: FSRS/SM-2 ratings and lapses, schema v2 migration and WAL, concurrent review writes from a desktop and phone thread (separate connections, no lost events), known-word tracking, dictionary packs (JSON, StarDict, SQLite), frequency tiers, conjugation checking, the offline story fallback, phoneme scoring and VAD fallbacks, reader import/comprehension/position, subtitle parsing, ffmpeg clip and frame, companion auth/due/review/audio and HTTP errors, and window workflows for lookup, reader, conjugation, stories, media and server controls.
- **Core-only boot:** in a fresh venv with none of `fsrs`, `fastapi`, `uvicorn`, `faster_whisper`, Piper or Kokoro installed, `server.api` and `server.app` imported, the window opened with Spanish, showed the SM-2 label, listed all eight tabs, and closed cleanly. The companion test module uses `importorskip`, so it skips itself when FastAPI is absent.
- **Real companion server:** started uvicorn on an ephemeral loopback port, fetched three due cards and the mobile page with a PIN, refused a request without one, and stopped the thread. The page has no external CDN.
- **`packaging/build-deb.sh` and `verify-deb.sh` — OK**: `lingua-lab_0.3.1_all.deb`, 12 decks and 144 cards, launch from a path with spaces, shortcut install/idempotence/removal, and a window that opens Spanish and reveals a card.
- **CI and release:** the GitHub CI matrix and the `v0.3.1` release workflow publish the package and checksum; both assets are downloaded and checksum-verified before this is called complete.

Not verified here, and not claimed as passing:

- Windows and macOS launchers and windows. They are included but this machine cannot run them.
- Real LM Studio, Ollama or llama.cpp replies; providers are tested against local fake servers.
- Real Piper, Kokoro, whisper.cpp or silero-vad audio, and no microphone or speaker was used. Speech, VAD and phoneme paths are tested with mocked or absent engines; `ffmpeg` clip and frame generation ran for real.
- Real EPUB files beyond the generated test fixtures, and no subtitle/media file from the wild.
- Screenshots, as explained above.

## What shipped in 0.3.1

- **Reliability fixes:** backup restore works across filesystems, same-card reviews are serialised, exports report truncation and keep imported media, closing the window stops media and speech, hands-free accepts stored alternatives and phonemes, EPUB and subtitle input are bounded and decoded correctly, and companion authentication/bind reporting are stricter. The install command uses an expanding wildcard.

- **Optional extras and packaging:** `core`, `speech`, `media`, `companion`, `dev` (plus legacy aliases), a `server` package in the Debian build, recommended ffmpeg/espeak/FastAPI packages, and a CI install that includes the companion tools.
- **Data:** schema v2 with WAL, known-word status, texts and media, audio/image on imported cards, and a shared connection safe across the window and server threads.
- **Offline vocabulary:** JSON/StarDict/SQLite dictionaries, frequency tiers, clickable words with status and Add to Deck, dashboard known-word count and **Review weakest**.
- **Speech quality:** `espeak-ng` phoneme comparison with word fallback, waveform and pitch overlay, silero-vad optional over an energy fallback, and a hands-free loop that never blocks the window.
- **Study:** conjugation trainer with tense/mood/pronoun/pattern filters and 23 verbs, i+1 stories with a labelled offline fallback, and keyboard-first review.
- **Immersion:** `.txt`/`.epub`/paste reader with chapter/line persistence, tri-state colours and a comprehension meter; subtitle player with translation track, loop, ffmpeg clips, frame extraction, yt-dlp URL import and Whisper transcripts.
- **Companion:** PIN-protected FastAPI endpoints, inline dark mobile page, card audio, WAL-safe review writes, host/port/PIN controls and an explicit LAN warning.

New settings include the dictionary and frequency folders, companion host and port, and the existing provider, scheduler, level, speech, cache and onboarding values. The PIN and chat transcripts stay in memory.
