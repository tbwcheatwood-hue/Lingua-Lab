# Lingua Lab

A native desktop study app for Linux, Windows, and macOS. It opens in its own window, not a browser. It uses Python 3.10+ and Tcl/Tk; there are no pip packages to install.

![Lingua Lab’s native window showing a Spanish café flashcard](docs/spanish-flashcard.jpg)

## What you can do

| Mode | How it works | Needs a model? |
| --- | --- | --- |
| Conversation | Exchange messages at your selected CEFR level. | Yes |
| Role-play | Practice everyday situations and get an occasional coaching note. | Yes |
| Correct my writing | Submit a sentence or short paragraph for a rewrite and short explanations in English. | Yes |
| Flashcards and quick quizzes | Study the built-in English-to-target-language decks and track your best quiz score. | No |

## Start the app

- **Ubuntu/Debian:** Download the [Ubuntu/Debian package](downloads/lingua-lab_0.1.0_all.deb?raw=true). Open it in your package installer, or run `sudo apt install "$HOME/Downloads/lingua-lab_0.1.0_all.deb"` if it is in Downloads. If you downloaded it elsewhere, substitute the actual path. Open **Lingua Lab** from your app menu. To uninstall without removing your progress, use `sudo apt remove lingua-lab`.
- **Other Linux distributions:** Extract the ZIP, install Python 3 and your distribution's Tkinter package, then run `python3 lingua_lab.py` from the extracted folder.
- **Windows:** Install [Python 3](https://www.python.org/downloads/windows/) with Tcl/Tk (included by default in the traditional installer). Extract the ZIP and open `Launch-Lingua-Lab.cmd` or run `py -3 lingua_lab.py` from the extracted folder.
- **macOS:** Install [Python 3](https://www.python.org/downloads/macos/), which includes Tk. Extract the ZIP and run `python3 lingua_lab.py` in the extracted folder. The `.command` launcher is an alternative; if it lost its executable bit while extracting, use `chmod +x Launch-Lingua-Lab.command` first.

To get the source and launchers, choose **Code → Download ZIP** on GitHub, then extract it, or use:

```bash
git clone https://github.com/tbwcheatwood-hue/Lingua-Lab.git
cd Lingua-Lab
```

## Practice

Pick a language and CEFR level (A1 to C2). **AI tutor** offers conversation, guided role-play, and writing correction. Start with an AI prompt or type your own. Role-play includes cafés, hotels, directions, introductions, and market shopping. Choose **Other language…** to request a different language or dialect. Output quality depends on your model.

**Offline practice** has flashcards and multiple-choice quizzes in Spanish (Latin America), French, German, Italian, Brazilian Portuguese, Japanese, Korean, Mandarin (Simplified), Dutch, Swedish, Turkish, and Polish. The two starter topics cover greetings and café phrases. Reviews prioritize due cards; “Practice again” schedules the card sooner and “I knew it” increases the interval. These decks are beginner-level regardless of the AI tutor setting. Use Ctrl+Enter (also Command+Enter on macOS) to send a tutor message. You can paste from system dictation; this app does not access a microphone.

## Connect a model

1. **LM Studio:** Make a multilingual chat/instruct model available. In **Developer**, start the local server. Default: `http://127.0.0.1:1234`. [Server guide](https://lmstudio.ai/docs/developer/core/server).
2. **Ollama:** Install a local chat model and start the app or run `ollama serve`. Default: `http://127.0.0.1:11434`. [API guide](https://docs.ollama.com/api/chat).
3. In Lingua Lab, open **Connection**, pick the provider, click **Refresh models**, and choose a model. If the list is unavailable but you know the exact model ID, enter it manually. Under **AI tutor**, click **Start with AI** or send a message.

Private LAN addresses are also supported. Only use a server you trust; it receives your tutor prompts. The app has no telemetry and rejects recognizable cloud model tags. Verify that your model server is not forwarding requests to cloud services. For a server token, prefer localhost or HTTPS; tokens stay in memory only. Tutor transcripts disappear when the window closes. Study progress and non-secret settings are stored in `LinguaLab/progress.json` under your user’s app data directory.

## Troubleshooting

- **No models listed:** Check that the provider’s local server is running, the port matches, and a chat model is available. Use the correct provider in Connection.
- **A model is listed but doesn’t reply:** Try a chat/instruct model rather than an embeddings model. A slower first reply can be normal while the model loads.
- **Windows or macOS won’t open the app:** Run `python -m tkinter` (or `python3 -m tkinter` on macOS) to check that your interpreter has Tk installed.
- **Some characters appear as boxes:** Install a font for the target writing system, then restart the app.

## File guide

| File | Purpose |
| --- | --- |
| `lingua_lab.py` | Native UI, tutor sessions, study flow, and local progress |
| `engines.py` | Model discovery, tutor prompts, and provider-specific HTTP requests |
| `lessons.py` | The two starter decks for each bundled language |
| `test_lingua.py` | Offline study, both API protocols, and native UI checks |
| `packaging/` | Debian package builder and Linux app-menu entry |

The Linux window and both API protocols were tested against local fixtures. Windows and macOS launchers ship with the source but have not been tested on those operating systems.

## Test and build

`python3 -m unittest -v test_lingua` tests study scheduling, API payloads, and model discovery with localhost fixtures. The native UI test runs when a display is available (`LINGUA_GUI_TEST=1` on Windows or macOS). On Debian-family systems, build the Linux package with `sh packaging/build-deb.sh`.
