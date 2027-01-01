<p align="center"><img src="docs/images/banner.svg" alt="Hermes OS. The private AI assistant that does the work, then proves it on your disk." width="100%"></p>

<p align="center">
  <a href="#install"><b>Install</b></a> ·
  <a href="#what-it-does"><b>What it does</b></a> ·
  <a href="#measured-not-claimed"><b>Measurements</b></a> ·
  <a href="#how-it-works"><b>How it works</b></a> ·
  <a href="README.fr.md"><b>Français</b></a>
</p>

<p align="center">
  <img alt="Runs on Linux and Windows" src="https://img.shields.io/badge/Linux%20%C2%B7%20Windows-0b0706?style=flat-square&labelColor=0b0706&color=c65d24">
  <img alt="AMD and NVIDIA, 8 to 96 GB" src="https://img.shields.io/badge/AMD%20%C2%B7%20NVIDIA-8%20to%2096%20GB-c65d24?style=flat-square&labelColor=0b0706">
  <img alt="No account, no cloud needed" src="https://img.shields.io/badge/cloud-not%20needed-c65d24?style=flat-square&labelColor=0b0706">
  <img alt="Interface in English and French" src="https://img.shields.io/badge/interface-English%20%C2%B7%20Fran%C3%A7ais-c65d24?style=flat-square&labelColor=0b0706">
</p>

Most assistants tell you the job is done. **Hermes OS looks at your disk and checks.**

It runs AI models on your own graphics card and gives them real work: sorting files, building small apps, answering mail drafts, planning the
week, making films. After each job it compares the folder before and after, runs the tests, and shows you the files. A job that claims
success but wrote nothing is flagged as **unverified**, whatever the model says.

<p align="center"><img src="docs/images/tour.webp" alt="A 16-second tour: a chat that lists the files it wrote, the Workshop, the memory, the Studio and the models" width="100%"></p>

## What it does

<table>
<tr>
<td width="50%"><img src="docs/images/workshop.webp" alt="The Workshop, drawn as a forge: a job moves from plan to build to checks"><br><b>Hands off long jobs.</b> The Workshop writes the plan, builds, has the result reviewed by a different model, starts the app for real, and only then says "done".</td>
<td width="50%"><img src="docs/images/memory.webp" alt="The memory, drawn as a galaxy of notes and tasks"><br><b>Remembers, in files you can read.</b> Facts wait for your approval. Notes stay plain Markdown, in an Obsidian vault if you have one.</td>
</tr>
<tr>
<td><img src="docs/images/studio.webp" alt="The Studio: the shots of a short film, their images and settings"><br><b>Makes images and films.</b> Text to storyboard to shots to final cut, with voice, sound and subtitles, through ComfyUI.</td>
<td><img src="docs/images/daily.webp" alt="The day as a ring: appointments, meals, mail to answer"><br><b>Runs the household.</b> Calendar, meals, shopping with prices, bills, mail that needs an answer. It drafts, you send.</td>
</tr>
<tr>
<td><img src="docs/images/arsenal.webp" alt="The Arsenal: every model as a cloud of points, sized by the memory it takes"><br><b>Finds the right model for your card.</b> Browse Hugging Face inside the app, see what fits, download, test, and give it a role.</td>
<td><img src="docs/images/guard.webp" alt="The Guard: autonomy level, services and approvals"><br><b>Asks first.</b> You set how much it may do alone. Deleting, sending or going online waits for your yes, on screen or on your phone.</td>
</tr>
</table>

You can also talk to it. Speech recognition, the model and the voice all run on the PC, and it answers while it works.

**What "checked" looks like.** Under the answer: the files really found on the disk, and a button that undoes the whole turn.

<p align="center"><img src="docs/images/chat.webp" alt="Under the answer: Verified on disk, 5 created files, Check, Cancel this turn" width="100%"></p>

<sub>Every screen here comes from the real app, filled with invented names and files. The speeds are real.</sub>

## All of it, on your phone

<p align="center"><img src="docs/images/phone-full.webp" alt="Seven phone screens fanned out: Home, Dialogue, Workshop, Arsenal, Memory, Studio and Guard, the whole of Hermes OS" width="100%"></p>

The Android app opens on Hermes, ready to talk. **One button, top right, opens the whole of Hermes OS**: the same seven places as on the PC, laid
out for a phone. Start a job in the Workshop, look through your memory, continue a film in the Studio, or change a model from the sofa or the train.

<p align="center"><img src="docs/images/phone.webp" alt="Three phone screens: the Workshop at work, the voice screen with Hermes, and the Guard with two requests waiting for a yes or a no" width="100%"></p>

- **You choose which phones see everything.** A linked phone can talk to Hermes, and accept or refuse one action at a time. The whole of Hermes OS opens only on the phones you allow, from the Guard on the PC.
- **One QR code installs the app and links it.** Point the phone's camera at the PC, on the same Wi-Fi. After that it works at home or on 4G, with no account and no network setup. No camera? Type an eight-character code. If your network blocks a direct link, the traffic goes through a public relay that only sees encrypted data. [Tailscale](https://tailscale.com) also works, if you already use it.
- **The work stays on the PC.** No model and no database run on the phone. When the PC is off, the app keeps what you write and hands it over when it comes back.
- **You can cut a phone off** from the PC at any time. An unused one loses its access after 90 days.

Android 10 or later. The app is being finished: its file is not in this repository yet, so for now you build it yourself from `android/`.

<sub>Montages of real screens, in French here, with invented data.</sub>

## Measured, not claimed

One PC, bought for games: Radeon RX 6800 (16 GB), Core i5-13500, 32 GB of RAM. Every number below comes from a test on that machine. The
method and the failures are in [docs/MODELES.md](docs/MODELES.md) and [CHANGELOG.md](CHANGELOG.md).

| What was measured | Result |
|---|---|
| A 27B model with a 196,608-token window, entirely on the 16 GB card | writes code at **109 tokens/s**, reads at 434 |
| A 35B model with a 524,288-token window, shared between card and RAM | **76 to 104 tokens/s**, finds the hidden fact at 5 depths out of 5 |
| 30 everyday questions asked three times to the full assistant | **93 %** right (88 % before its harness was reworked) |
| 59 spoken sentences: did each one go to the right place? | **58** did |
| Voice: from the end of your sentence to its first words | **1.5 to 1.7 s** |

And what is slow: before its first written word, the chat agent reads about 22,000 tokens of tools and notes. Count 10 to 20 seconds for the first answer, up to a minute if the model has to load first. After that, a simple question gets its first word in 2 to 3 seconds; ten seconds or more when it needs a tool.

## The models behind it

These are the models that hold each role on that same PC. You can change every one of them in the Arsenal. Speeds are in tokens per second:
"reads" is how fast the model takes in your text and files, "writes" is how fast it answers. A token is a bit less than a word.

| Role | Model | Window | Memory | Reads | Writes |
|---|---|---:|---|---:|---:|
| **Chat**, proposed for a 16 GB card | Ternary Bonsai 2.5 27B | 196,608 | 11.9 GB, all on the card | 434 | 109 code, 57 prose |
| **Chat**, very long conversations | Swift-Heretic 35B ¹ | 524,288 | 14.8 GB of card + 17 GB of RAM | 1,421 to 1,584 | 76 to 104 |
| **Voice**: understands and answers | Ternary Bonsai 2.5 27B | 65,536 | 9.9 GB | not measured | 78 code, 56 prose |
| **Voice**: does the work in the background | LFM3 1.7B | 65,536 | 2.5 GB | 2,287 | about 150 |
| **Workshop**: builds | Mistral 5 Nano (NemoChonk 95B Compact) | 262,144 | 14.3 GB of card + 16 GB of RAM | 361 to 415 | 38 to 39 |
| **Workshop**: reviews the code | Muse Glimmer 1.5 30B | 262,144 | 14.1 GB, all on the card | about 323 | 45 to 50 code, 31 to 37 prose |
| **Workshop**: looks at the screens it built | Swift-Heretic 35B, light setting ¹ | 262,144 | 14.8 GB of card + 5.6 GB of RAM | 1,400 to 1,492 | 73 to 91 |

¹ A community variant of Qwen4 **without a content filter**. It is a personal choice on this PC, not the model proposed at installation.

<details>
<summary><b>The exact settings</b></summary>

| Model | Engine | Cache (KV) | Speed-up | Sampling |
|---|---|---|---|---|
| Ternary Bonsai 2.5 27B (Q2_0) | llama.cpp | q4_0 | MTP + ngram-mod | temperature 1.0, top_p 0.95, top_k 20 (0.7 / 0.8 / 20 without thinking; temperature 0.7 for voice) |
| Swift-Heretic 35B | Strata, experts in RAM | q4_0 | MTP (`--spec 4`) | temperature 1.0, top_p 0.95, top_k 20 |
| LFM3 1.7B (Q8_0) | llama.cpp, `-ub 32` | q4_0 | none | temperature 0.1, top_k 50, repetition 1.1 |
| Mistral 5 Nano | Strata, experts in RAM | q8_0 | none | temperature 1.0, top_p 1.0, min_p 0.005, high effort |
| Muse Glimmer 1.5 30B (IQ3_S) | llama.cpp | q4_0 | DFlash draft + ngram-mod | temperature 1.0, top_p 0.95, top_k 64 |

</details>

Around them, small models do the rest: faster-whisper small listens and Pocket TTS speaks, both on the processor, LFM3-Omni 2B looks at images for
the voice, and granite-embedding-r2 311M searches your notes by meaning.

Only one big model holds the card at a time: when the Workshop starts, the chat model makes room.

## How it works

<p align="center"><img src="docs/images/how-it-works.svg" alt="You ask. Hermes Agent plans and picks its tools. A local model writes on your graphics card. Aegis holds anything risky until you approve. The disk is compared before and after, and you can undo." width="100%"></p>

- **[Hermes Agent](https://github.com/NousResearch/hermes-agent)**, by Nous Research, is the brain. It thinks and chooses its tools. Hermes OS never second-guesses it: a test fails if any code tries.
- **Hermes OS** is everything around it: models, workspace, security, memory, checks, and the screen.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** and Strata run the models. Only one big model holds the card at a time, and nothing loads without a reservation.
- **Its terminal is a container** without privileges, whose network goes through an allow-list.

[ARCHITECTURE.md](ARCHITECTURE.md) has the full picture, and [docs/SECURITE.md](docs/SECURITE.md) says what is protected and what is still open.

## Install

**Linux** (Ubuntu, Debian, Fedora, openSUSE, Arch, and [Omarchy](https://omarchy.org), where it was born). Download this repository (Code, then Download
ZIP) and unzip it where you want to keep it, or clone it. Open a terminal in that folder (in most file managers: right-click inside it, then "Open in
Terminal") and run:

```bash
./install.sh
```

It first lists the tools your system is missing (Git, Node.js, Docker, the graphics driver…), says what each one is for, and installs them if you
agree. Your system asks for your password itself. `./install.sh --dry-run` only shows what would be done.

Hermes OS stays in that folder: don't delete or move it afterwards.

On Omarchy, use `./packaging/omarchy/bootstrap.sh`: it also follows your theme and adds the menu entry.

**Windows 10 and 11**: download the installer from the [Releases](../../releases) page. No terminal needed. It brings everything it needs, and installs WSL
and Docker Desktop first if they are missing: Windows asks for your approval once, then for a restart.

Or with one line in PowerShell, with no page to click through. It gets the same installer, checks its fingerprint and runs it:

```powershell
irm https://raw.githubusercontent.com/hermes-os-app/hermes-os/main/install.ps1 | iex
```

The first screen looks at your graphics card and proposes the models that fit, with their size and licence. No model is downloaded before
you agree.

| Graphics card | Model proposed first |
|---|---|
| 8 GB | a 35B model shared with 32 GB of RAM, or a 27B with 16 GB (slow: about 10 tokens/s) |
| 12 to 16 GB | the same, or a 27B entirely on the card, up to a 196k window |
| 24 to 32 GB | the 35B in finer versions |
| 48 GB and more | a 95B model |

Without a graphics card, the chat works with a small model, but the Workshop, which builds applications, is not available.

Really tried so far: an RX 6800 on Linux and Windows, and an RTX 3060 Ti on Windows. Other sizes are chosen by calculation, and several cards together are
untested. [Tell us how yours goes](../../issues), good or bad. macOS is planned.

## Is it for you?

**Yes**, if you want an assistant that touches real files, on your own machine, and you want to see the evidence.

**Not yet**, if you only want a chat window for local models. [LM Studio](https://lmstudio.ai), [Ollama](https://ollama.com),
[Open WebUI](https://github.com/open-webui/open-webui) and [Jan](https://github.com/janhq/jan) are simpler, and good. Hermes OS is also made for
one person and one PC: it is not a server for a team.

Local models get things wrong. That is the reason for the checks, not something they hide.

## Read more

The guides are written in French for now. Translations are a welcome first contribution.

| To… | Read |
|---|---|
| use the app day to day | [docs/UTILISATION.md](docs/UTILISATION.md) |
| install, update, repair, back up | [docs/EXPLOITATION.md](docs/EXPLOITATION.md) |
| know which models, and why | [docs/MODELES.md](docs/MODELES.md) |
| make images and films | [docs/STUDIO.md](docs/STUDIO.md) |
| connect Telegram, Obsidian, your calendar, your phone | [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) |
| see what is done and what is next | [ROADMAP.md](ROADMAP.md) |

**Contribute**: start with [CONTRIBUTING.md](CONTRIBUTING.md). **Report a security problem**: [SECURITY.md](SECURITY.md).

**Licence**: Hermes OS is free software under the [AGPL-3.0](LICENSE). You can use it, change it and share it. If you distribute a modified
version, or offer it to others over a network, you must share its source under the same licence. Code and fonts taken from other projects:
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Every component and model: [docs/LICENCES.md](docs/LICENCES.md). Two limits to know: MiniMax H3,
one of the video models, is not licensed for use in the European Union (LTX 2.5 is the alternative), and the ready-made wake word is for
non-commercial use only.
