# Lingua Lab

A native desktop study app for Linux, Windows, and macOS. It opens in its own window, not a browser. It uses Python 3.10+ and Tcl/Tk. Offline practice needs no model and no extra package.

![Lingua Lab’s native window showing a Spanish café flashcard](docs/spanish-flashcard.jpg)

## What you can do

| Mode | How it works | Needs a model? |
| --- | --- | --- |
| Conversation | Exchange messages at your selected CEFR level. | Yes |
| Role-play | Practice everyday situations and get an occasional coaching note. | Yes |
| Correct my writing | Submit a sentence or short paragraph for a rewrite and short explanations in English. | Yes |
| Flashcards and quick quizzes | Study the built-in English-to-target-language decks and track your best quiz score. | No |

Spanish (Latin America) is the default. The twelve starter languages work offline.

## Install

### Ubuntu / Debian (recommended)

1. Open the [latest release](https://github.com/tbwcheatwood-hue/Lingua-Lab/releases/latest) and download `lingua-lab_<version>_all.deb` and `SHA256SUMS.txt`.
2. Check the file before you install it:

   ```bash
   cd ~/Downloads
   sha256sum --check SHA256SUMS.txt
   dpkg-deb --info lingua-lab_*.deb
   sudo apt install "$PWD/lingua-lab_*.deb"
   ```

   `dpkg-deb --info` shows the package name, version, and the `python3` and `python3-tk` dependencies. Use the absolute path (`"$PWD/..."`), not a relative name: `apt` resolves a bare filename as a package name, not as a file.

3. Open **Lingua Lab** from your app menu.

Add a desktop shortcut for the current user:

```bash
lingua-lab-shortcut
```

The command uses your configured XDG Desktop directory, writes one `Lingua Lab.desktop` file, and changes nothing else. Run it again after an upgrade; it is safe to repeat. It exits with status 2 and a clear message when the app is not installed. When the desktop does not trust the new file, it prints the right-click **Allow Launching** step and the `gio set` command.

To uninstall without removing your progress: `sudo apt remove lingua-lab`.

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

The launchers change into their own folder first, so they work from a path that contains spaces. On macOS, if extraction lost the executable bit, run `chmod +x Launch-Lingua-Lab.command`.

Optional, for an installed copy with the development tools:

```bash
python3 -m pip install -e ".[dev]"
lingua-lab
python3 -m pytest
```

## Practice

Pick a language and CEFR level (A1 to C2). **AI tutor** offers conversation, guided role-play, and writing correction. Start with an AI prompt or type your own. Choose **Other language…** to request a language or dialect that is not bundled; the tutor supports it, offline decks do not.

**Offline practice** has flashcards and multiple-choice quizzes in Spanish (Latin America), French, German, Italian, Brazilian Portuguese, Japanese, Korean, Mandarin (Simplified), Dutch, Swedish, Turkish, and Polish. The two starter topics cover greetings and café phrases. Reviews prioritize due cards. After you reveal a card, choose **Again**, **Hard**, **Good**, or **Easy**; the app schedules the next review from that answer. Use Ctrl+Enter (Command+Enter on macOS) to send a tutor message. You can paste from system dictation; the app does not use a microphone.

Reviews are scheduled with FSRS when the optional `fsrs` package is installed (the pip install includes it), and with the built-in SM-2 scheduler otherwise. The practice tab names the scheduler in use, so the label always matches what runs.

**Drills:** choose **Flashcards**, **Cloze** or **Dictation** next to the topic.

- **Cloze** shows the target phrase with the last part blanked and asks you to type it. A phrase of one word is asked whole.
- **Dictation** speaks the phrase (R, or S for slow) and you type it or say it (M).

Both drills normalise whitespace, Unicode and punctuation, accept the alternatives stored with a card, and keep meaning-changing pairs apart: a missing accent is accepted with a note, but not when the deck has both `sí` and `si`. When an answer is accepted without its accents, the standard spelling is shown.

## Keyboard

Shortcuts work only when a text field does not have focus, so typing never triggers them. Every shortcut has a button next to it.

| Key | Action |
| --- | --- |
| Space | Reveal the flashcard |
| 1, 2, 3, 4 | Again, Hard, Good, Easy |
| R | Replay the phrase or the last tutor reply |
| S | Replay at 0.75× |
| M | Start or stop push-to-talk recording |
| L | Look up the selection, or the current phrase |
| Esc | Stop speech or recording, cancel a request, return |

## Progress and lookup

The **03 Progress** tab shows due today by local day, the local-day streak, accuracy over the last 30 days as a small chart, and the weakest cards. Language and deck filters narrow every number. Empty states explain what to do first.

Select words in a tutor reply (or in the revealed phrase) and press **L**, or double-click a reply. The lookup window opens beside the lesson, so study continues while it loads. Definitions are labelled **model-generated — check them with a dictionary**, and **Add to Deck** turns a definition into an imported flashcard. Without a model the lookup says so and the lesson stays usable.

On first launch the app opens a Spanish starter lesson and offers local AI setup as a separate step.

## Connect a model

1. **LM Studio:** make a multilingual chat/instruct model available. In **Developer**, start the local server. Default: `http://127.0.0.1:1234`. [Server guide](https://lmstudio.ai/docs/developer/core/server).
2. **Ollama:** install a local chat model and start the app, or run `ollama serve`. Default: `http://127.0.0.1:11434`. [API guide](https://docs.ollama.com/api/chat).
3. **OpenAI-compatible:** any local server with `/v1/models` and `/v1/chat/completions`, for example llama.cpp. Default: `http://127.0.0.1:8080`. The token field is optional.
4. In Lingua Lab, open **Connection**, pick the provider, click **Refresh models**, and choose a model. If the list is unavailable but you know the exact model ID, enter it manually. **Test connection** reports the server and the selected model separately: reachable, model missing, or model answered.

Role-play and writing correction ask for a JSON schema (`response_format` for OpenAI-style servers, `format` for Ollama) and validate the reply. A model that ignores the schema still produces a readable plain-text answer. Role-play covers a café, travel, casual chat, hotels, directions, introductions and markets.

Private LAN addresses are also supported. Only use a server you trust; it receives your tutor prompts. The app has no telemetry and rejects recognizable cloud model tags. For a server token, prefer localhost or HTTPS; tokens stay in memory only. Tutor transcripts disappear when the window closes.

## Speech (optional)

Local text-to-speech via **Piper**, **Kokoro** or a system voice (`espeak-ng`), with normal and 0.75× playback, and local speech recognition via **faster-whisper** or **whisper.cpp**. Install one with `python3 -m pip install -e ".[ai-speech]"` and choose the engine in **Connection → Speech**. The app never downloads a model and never sends audio anywhere.

Use **Hear it** / **Replay reply** (R), **Slow** (S) and **Speak it** (M) on a revealed flashcard or a tutor reply. A red recording indicator shows while the microphone is open, the raw audio is deleted after transcription, and the window shows what the recognizer heard with the words that differ. That is a transcription match, not a pronunciation score. Generated audio is cached with a size limit and a **Clear audio cache** button. Missing engines are named in the Speech lines, not hidden.

Model setup, licenses (Piper GPL-3.0, espeak-ng GPL-3.0, Kokoro Apache-2.0, faster-whisper and whisper.cpp MIT, and the terms of each voice or model file) and troubleshooting are in [docs/SETUP.md](docs/SETUP.md).

## Data

Study data is a SQLite database in your user data folder:

- Linux: `~/.local/share/LinguaLab/lingua_lab.db`
- macOS: `~/Library/Application Support/LinguaLab/lingua_lab.db`
- Windows: `%LOCALAPPDATA%\LinguaLab\lingua_lab.db`

The database holds card state, every review event, quiz scores, streaks and settings. Each review writes the event and the new card state in one transaction. Schema migrations are transactional and recorded, so starting the app twice is safe.

**Upgrading from v0.1:** the first start imports `LinguaLab/progress.json` automatically. Card schedules, best quiz scores, preferences, provider settings and counters are kept. A copy of the original file is written to `LinguaLab/backups/`, and the original is left in place. No review history or streak is invented from the old totals, so a fresh import shows no past reviews.

**Backup and restore** are in **Connection → Your data**. A backup is a zip with a consistent database copy and a SHA-256 manifest. Restore checks the manifest and the database integrity first, then keeps a `lingua_lab.pre-restore-<stamp>.db` copy of the current data. Backups never contain tokens or chat transcripts.

## Import and export

**Import cards** accepts CSV and Anki `.apkg` files. Every import shows a preview first, with the valid, duplicate and invalid rows counted and listed. For CSV you choose the front and back columns and re-read the file. Choose **Skip duplicates** or **Merge** (update the stored copy); the accepted rows are written in one transaction. Imported cards appear as a topic named **Imported** (or the topic you type).

Anki archives are read without extracting them: paths are checked, archive and note counts are capped, and card HTML is reduced to plain text. Card templates and scripts never run. Older `collection.anki2` archives and zstd-compressed `collection.anki21` archives are supported; the second kind needs the optional `zstandard` package (`python3 -m pip install .[anki]`), and the app says so if it is missing. Anki maps the first field to the front and the second field to the back.

Export the current deck as JSON, or the progress as JSON or CSV, from **Connection → Your data**. JSON deck exports use the same versioned format as the starter decks, so they can be kept as a deck of your own.

## Troubleshooting

- **No models listed:** Check that the provider's server is running, the port matches, and a chat model is available. Use the correct provider in Connection.
- **A model is listed but doesn't reply:** Try a chat/instruct model rather than an embeddings model. A slower first reply is normal while the model loads.
- **Windows or macOS won't open the app:** Run `python -m tkinter` (or `python3 -m tkinter` on macOS) to check that your interpreter has Tk.
- **Some characters appear as boxes:** Install a font for the target writing system, then restart the app.
- **The desktop shortcut does nothing:** Run `lingua-lab-shortcut` again and read its message. A shortcut that is not trusted must be allowed from the right-click menu.

## File guide

| Path | Purpose |
| --- | --- |
| `lingua_lab.py` | Thin entry point: imports the window and starts it |
| `core/` | Deck loader, SQLite store, schedulers, study session, legacy import, import/export and jobs |
| `decks/` | Versioned JSON starter decks with stable card IDs |
| `engine/` | Provider adapters, prompts and bounded HTTP |
| `ui/` | Window, views, progress dashboard, dialogs, widgets and shortcuts |
| `decks/` | Versioned JSON starter decks |
| `engines.py`, `lessons.py` | Compatibility shims for the v0.1 import paths |
| `engine/speech.py` | Optional local TTS, playback, recording, transcription and the audio cache |
| `docs/SETUP.md` | Provider, speech, data and troubleshooting guide |
| `test_lingua.py` | Offline study, both API protocols, and native UI checks |
| `packaging/` | Debian builder, desktop entry, icon and shortcut command |
| `packaging/verify-deb.sh` | Verifies a built `.deb` from a throwaway root |

The Linux window and both API protocols were tested against local fixtures. Windows and macOS launchers ship with the source but have not been tested on those operating systems.

## Test and build

```bash
python3 -m pytest              # or: python3 -m unittest -v test_lingua
sh packaging/build-deb.sh      # writes dist/lingua-lab_<version>_all.deb
sh packaging/verify-deb.sh dist/lingua-lab_*_all.deb
```

The native UI test runs when a display is available (`LINGUA_GUI_TEST=1` on Windows or macOS). The release workflow in `.github/workflows/release.yml` runs when a `v*` tag is pushed: it tests the source, builds and verifies the package, and attaches the `.deb` and `SHA256SUMS.txt` to the release.
