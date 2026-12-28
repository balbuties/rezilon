# Rezilon

A voice companion for Windows that runs on your own PC. Say **"Hey Reze"** and talk to her.

She opens apps, plays music, finds files, takes notes, sets timers, does sums, remembers what you tell her, and keeps you company. When she isn't needed she sleeps, and your graphics card is free again.

## Install

1. Install [Ollama](https://ollama.com/download/windows). It runs her brain. If anything else is missing, the setup tells you and links to Microsoft's page for it.
2. Download **Rezilon-Setup.exe** from [Releases](https://github.com/balbuties/rezilon/releases/latest) and open it.
3. Pick a brain and press **Install**.

You need Windows 10 or 11, a microphone, and 6 to 9 GB of free space. A graphics card with 8 GB runs the smarter brain. Without one she still works, but answers slowly.

Windows may say "Windows protected your PC", because the setup has no paid signature. **More info**, then **Run anyway** opens it. If your antivirus names an actual threat, don't run it, and open an issue here.

## Use

| Say | What happens |
|---|---|
| "Hey Reze" | She wakes up and listens |
| "Hey Reze, open Discord" | Opens an app |
| "Play some lofi" | Plays it on YouTube Music |
| "Set a timer for 10 minutes" | She tells you when it's over |
| "Remember that my exam is on Tuesday" | She keeps it, and asks how it went |
| "Forget everything" | Clears what she remembers |
| "Let's do a video call" | Opens the cafe |
| "Whisper mode" | She answers in text only |
| "Bye bye" | She goes back to sleep |

Your settings, notes and her memories are in **Start menu > Rezilon data**. What you put in `settings.toml` wins over [the settings she comes with](app/config.toml).

## Privacy

What you say is understood on your PC and never uploaded. She goes online only to play music or videos you ask for, and for the optional online voice (Fish Audio), which is off. The setup downloads her parts from the official places listed in [downloads.json](app/downloads.json), and checks each file's fingerprint.

## What the setup does

It installs for your user only and never asks for administrator rights. Everything goes into `%LOCALAPPDATA%\Rezilon`. To remove it, use Windows' **Installed apps**.

## Build it yourself

`python pack.py` makes the program package. The setup is in [setup](setup): put `uv-x86_64-pc-windows-msvc.zip` from [uv 0.14.0](https://github.com/astral-sh/uv/releases/tag/0.14.0) there as `uv.zip`, then run `cargo build --release`.

## Credits

See [CREDITS.md](CREDITS.md). Reze is a character from *Chainsaw Man* by Tatsuki Fujimoto. This is a free fan project, not connected to or approved by its owners.
