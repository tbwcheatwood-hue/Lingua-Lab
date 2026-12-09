# Setup

Lingua Lab opens with a Spanish starter deck and needs no network, no model and no extra Python package. Everything below is optional.

## First run

Start the app and open **02 Offline practice**. The first card is *Hello* → *Hola*. Press **Reveal translation**, then choose **Again**, **Hard**, **Good** or **Easy**. Your answer sets the next due date. The practice tab shows which scheduler is active:

- **FSRS** when the `fsrs` package is installed (`pip install -e .` installs it).
- **SM-2** when it is not, for example in the Debian package. Reviews still work and the label says SM-2.

## Local model

### LM Studio

1. Make a multilingual chat or instruct model available.
2. Open **Developer** and start the local server. It defaults to `http://127.0.0.1:1234`.
3. In Lingua Lab open **03 Connection**, choose **LM Studio**, press **Refresh models**, then **Test connection**.
4. **Test connection** first checks that the server answers, then that the selected model can answer. The two results are reported separately.

### Ollama

1. `ollama pull` a chat model, then start the app or run `ollama serve`.
2. In **Connection** choose **Ollama** (default `http://127.0.0.1:11434`), refresh, choose a model, test.

### OpenAI-compatible server

Any local server that speaks `GET /v1/models` and `POST /v1/chat/completions` works, for example llama.cpp's server. Choose **OpenAI-compatible**, enter the base address and port (default `http://127.0.0.1:8080`), refresh and pick a model. A token is optional; it stays in memory and is never written to disk or a log.

Only loopback addresses and private LAN ranges are accepted. A public address is refused before any request is sent, so the app cannot be pointed at a cloud service by accident. If you run a model on a trusted LAN machine, enter that machine's private address and port.

Structured replies are requested where the server supports them: `response_format` with a JSON schema for OpenAI-style servers, `format` with the schema for Ollama. Every reply is validated. If the model ignores the schema, the app shows a readable plain-text answer instead of an error.

## Speech (optional)

Speech is only used when you install a local engine and choose a model. The app never sends audio anywhere. Piper and whisper.cpp use model files you choose. faster-whisper and Kokoro can download a model on first use unless a local model or cached copy is available. For an offline-only setup, point them at local files.

### Text to speech

| Engine | Install | Notes |
| --- | --- | --- |
| Piper | `pip install piper-tts` | Choose a voice `.onnx` file from the Piper voices collection. The binary and the model must both exist; point **Piper model** at the `.onnx` file. Piper (piper1-gpl) is GPL-3.0; each voice file has its own license, often CC BY 4.0 or public domain. Check the voice card before you redistribute audio. |
| Kokoro | `pip install kokoro soundfile` | Apache-2.0 code. Voices are separate weight files with their own terms. Set a voice such as `af_heart` in **Kokoro voice**. Kokoro can download its model and voice from Hugging Face on first use unless they are cached. |
| System voice | `sudo apt install espeak-ng` | espeak-ng is GPL-3.0. It is the fallback and works offline for every bundled locale. |

Playback needs one of `paplay`, `aplay` or `ffplay`. Both normal and 0.75× speed are available; the speed is part of the cache key, so the two files never collide. Generated audio is cached in the user cache directory (`~/.cache/LinguaLab/speech` on Linux). The limit defaults to 200 MB, oldest files are removed first, and **Clear audio cache** removes all generated audio.

### Speech to text

| Engine | Install | Notes |
| --- | --- | --- |
| faster-whisper | `pip install faster-whisper` | MIT-licensed code; it downloads a Whisper model on first use into its own cache unless you point **Whisper model** at a local model. Whisper model weights are MIT. |
| whisper.cpp | Build `whisper-cli` and put it on `PATH` | MIT. Download a `ggml-*.bin` model and choose it in **Whisper model**. |

Recording uses `arecord` or `ffmpeg`. Press **Speak it (M)** on a revealed card, or **Shadow reply (M)** in the tutor, and press M again to stop. A red **● RECORDING** indicator shows while the microphone is open. The recording is transcribed, the raw audio file is deleted immediately, and the window shows what the recognizer heard plus the words that differ from the target. That comparison is a transcription match, not a pronunciation score.

If no engine is available, the buttons still explain exactly what is missing instead of failing silently.

## Data, backup and migration

- Linux: `~/.local/share/LinguaLab/lingua_lab.db`
- macOS: `~/Library/Application Support/LinguaLab/lingua_lab.db`
- Windows: `%LOCALAPPDATA%\LinguaLab\lingua_lab.db`

A v0.1 `progress.json` in the same folder is imported once, on first start. The original is copied to `backups/` and left in place. Card schedules, best quiz scores, provider settings and counters are kept; review history and streaks are not invented. The import is marked in the database, so it never runs twice.

**Connection → Your data** has the import, export, backup and restore tools. A backup is a zip with a consistent database copy and SHA-256 checksums. Restore verifies every checksum and the SQLite integrity check before it replaces the database, and keeps a `lingua_lab.pre-restore-<stamp>.db` copy of the previous one.

## Troubleshooting

- **"Server reached" but the model does not answer.** The server is up but the model is not loaded, is an embeddings model, or needs more memory. Test with a smaller chat model.
- **No models are listed.** The address or port is wrong for the provider, or no model is installed. LM Studio and Ollama use different ports and different API paths.
- **A cloud model name is rejected.** Lingua Lab refuses names with a `:cloud` or `/cloud` tag. Choose a model that runs on your machine.
- **No speech.** Read the **Speech** lines in Connection: they name every missing binary or package.
- **A recording is empty.** Check that the microphone is connected and that `arecord -l` lists a capture device. You can set an input device in the database setting `speech.input_device` (for example `plughw:1,0`) if the default is wrong.
- **The desktop shortcut does not start the app.** Run `lingua-lab-shortcut` again and read the message. An untrusted shortcut must be allowed from the right-click menu.
