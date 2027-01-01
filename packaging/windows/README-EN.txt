HERMES OS ON WINDOWS: TRIAL GUIDE

Before you start
  - Windows 11 up to date. Hermes OS recognises your graphics card (NVIDIA, AMD or Intel) and your memory, then picks the engine
    and the model that suit them. Comfortable: an 8 GB card and 16 GB of RAM. Below that, a small model answers.
  - The card's driver: if it is missing, the installer asks Windows for it.
  - Free space: 25 GB to start light, 65 for Essential, 75 for Complete, 150 with the Studio.
  - No administrator rights needed, except for WSL and Docker Desktop: if one is missing, the installer adds it before
    Hermes OS and Windows asks you to accept once. A restart is offered, and the rest resumes by itself afterwards.

1. Install (10 to 20 minutes)
  a. Run HermesOS-Installation.exe.
  b. Windows shows "Windows protected your PC": the installer is not signed. Click "More info", then "Run anyway".
  c. The installer checks your PC, measures your connection, says how long each choice takes and which one fits.
     With a second drive, it asks where to put the models. When in doubt: Start light, the rest can be added later.
  d. Hermes OS opens in its own window at the end. Afterwards: the Desktop icon.

2. Models (3 GB to start light, 38 to 111 GB otherwise)
  They download while you look around. If the connection drops, the download resumes by itself. The PC does not go to
  sleep meanwhile, and a notification tells you when the first model is ready.
  Follow everything in Guard, Services, "Install status". "Ready" means really tried on your PC.

3. Add, repair or remove
  Same page, one button per line. Studio video (MiniMax H3) is added there. Its licence forbids using it in the European
  Union, the United Kingdom, South Korea and the United States without written consent from MiniMax: Hermes OS tells you,
  then lets you decide.

4. Update
  Hermes OS tells you when a version is out: Guard, Services, "Updates", then update. It stops for a few minutes.
  Your data and models stay. If the new version does not start, the previous one comes back.
  If the computer that publishes is off, Hermes OS tries again every hour.
  If you are given a new HermesOS-Installation.exe: put it in your Downloads, then search for updates.

5. If something does not work
  a. Start menu, Hermes OS, "Repair". It picks up where the installation stopped.
  b. Otherwise "Support report" puts hermes-os-rapport.txt on the Desktop. Read it, then send it.
  Logs: %LOCALAPPDATA%\HermesOS\logs and %LOCALAPPDATA%\Programs\HermesOS\installation.log

Known limits
  - Tried only once on a real NVIDIA card (RTX 3060 Ti), and never yet on an AMD or Intel card under Windows.
  - You can dictate and have answers read aloud. The continuous voice assistant needs more than 8 GB of card memory.
  - One large model at a time on the card.

Uninstall: Start menu, Hermes OS, "Uninstall". It asks whether to keep your conversations, memory and models. If you delete
everything, it also offers to remove Hermes Agent when Hermes OS installed it. Docker, Obsidian and your vault always stay.
