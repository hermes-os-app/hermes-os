<#
Avant de copier quoi que ce soit : ce PC peut-il faire marcher Hermes OS ? Lancé par l'installeur (HermesOS.iss), une ligne par point :
    ETAT|nom|ce qui est mesuré|quoi faire        ETAT : ok, alerte (on peut continuer) ou bloque
Et ce qui sert à conseiller une formule, sans s'afficher :
    disque|D:\|Go libres     studio|oui     page|adresse du pilote     debit|octets par seconde     conseil|numéro de la formule     outils|Pilote WSL Docker
Aucune mesure n'est supposée : ce qui ne se lit pas est dit « non lu », en alerte.
#>
param([Parameter(Mandatory)][string]$Sortie, [string]$Langue = 'fr')
# L'installeur est un programme 32 bits : le PowerShell qu'il lance l'est aussi, et Windows y cache wsl.exe, nvidia-smi.exe et le dossier de Docker. Tout
# passait en essai direct, et échouait depuis le .exe (2027-01-01).
if ($env:PROCESSOR_ARCHITEW6432) {
    $suite = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Sortie', $Sortie, '-Langue', $Langue)
    & "$env:SystemRoot\Sysnative\WindowsPowerShell\v1.0\powershell.exe" @suite
    exit $LASTEXITCODE
}
$ErrorActionPreference = 'SilentlyContinue'
$lignes = New-Object System.Collections.Generic.List[string]
function T([string]$fr, [string]$en) { if ($Langue -eq 'fr') { $fr } else { $en } }
$Go = T 'Go' 'GB'
function Dire([string]$etat, [string]$nom, [string]$mesure, [string]$faire = '') { $lignes.Add("$etat|$nom|$mesure|$faire") }

# ── La carte graphique, de n'importe quelle marque ──
# Le numéro de fabricant se lit même sans pilote ; la mémoire vient du registre, `AdapterRAM` s'arrêtant à 4 Go (comme `materiel.py`).
$marques = @{ '10DE' = 'NVIDIA'; '1002' = 'AMD'; '8086' = 'Intel' }
$fiches = @(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*')
$cartes = @(Get-CimInstance Win32_VideoController | Where-Object { $_.PNPDeviceID -match '^PCI\\VEN_(10DE|1002|8086)&' } | ForEach-Object {
    $nom = $_.Name; $marque = $marques[([regex]::Match($_.PNPDeviceID, 'VEN_(\w{4})')).Groups[1].Value]
    $octets = $fiches | Where-Object DriverDesc -eq $nom | ForEach-Object { $_.'HardwareInformation.qwMemorySize' } | Sort-Object -Descending | Select-Object -First 1
    [pscustomobject]@{ Marque = $marque; Nom = $nom; Vram = [math]::Round([double]$octets / 1GB); Pilote = $nom -match 'NVIDIA|GeForce|Quadro|AMD|Radeon|Intel' }
})
$smi = @("$env:SystemRoot\System32\nvidia-smi.exe", "$env:ProgramFiles\NVIDIA Corporation\NVSMI\nvidia-smi.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
$lu = if ($smi) { (& $smi --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits | Select-Object -First 1) -split ', *' }
if ($lu.Count -eq 3) {
    $cartes = @($cartes | Where-Object Marque -ne 'NVIDIA') + [pscustomobject]@{ Marque = 'NVIDIA'; Nom = $lu[0]; Vram = [math]::Round([double]$lu[1] / 1024); Pilote = $true }
}
# La plus grande sert ; une carte dédiée sans pilote passe devant la puce graphique du processeur.
$carte = $cartes | Sort-Object { if (-not $_.Pilote -and $_.Marque -ne 'Intel') { 999 } else { $_.Vram } } -Descending | Select-Object -First 1
$vram = if ($carte) { $carte.Vram } else { 0 }
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
# Les seuils sont ceux de `backend/installation/principal.py` et de `installer/studio_carte.py` (`test_paquet_windows.py` les compare).
$grand = ($vram -ge 8 -and $ram -ge 16) -or ($vram -ge 12 -and $ram -ge 8)
$studio = $vram -ge 8 -and ($carte.Marque -eq 'NVIDIA' -or ($carte.Marque -eq 'AMD' -and $carte.Nom -match 'RX (?:6[4-9]\d0|7[6-9]\d0|90\d0)|R9700|Ryzen AI'))
$absents = @()
$nomCarte = T 'Carte graphique' 'Graphics card'
if (-not $carte) {
    Dire alerte $nomCarte (T 'aucune carte NVIDIA, AMD ou Intel' 'no NVIDIA, AMD or Intel card') (T 'Hermes OS marche quand même, avec un petit modèle, plus lentement.' 'Hermes OS still works, with a small model, more slowly.')
} elseif (-not $carte.Pilote -or -not (Test-Path "$env:SystemRoot\System32\vulkan-1.dll")) {
    $absents += 'Pilote'
    Dire alerte $nomCarte "$($carte.Marque), $(T 'son pilote manque' 'its driver is missing')" (T 'Rien à faire : Hermes OS le demande à Windows juste avant de s''installer.' 'Nothing to do: Hermes OS asks Windows for it right before installing.')
} elseif ($vram -ge 8) {
    Dire ok $nomCarte "$($carte.Nom), $vram $Go" (T 'Hermes OS prend le moteur et le modèle faits pour elle.' 'Hermes OS picks the engine and the model made for it.')
} else {
    # Une puce graphique de processeur emprunte sa mémoire au PC : « 0 Go » ne dirait rien à personne.
    Dire alerte $nomCarte "$($carte.Nom)$(if ($vram) { ", $vram $Go" })" (T 'Un petit modèle répondra. Les grands et la création d''images demandent une carte de 8 Go.' 'A small model will answer. Large ones and image creation need an 8 GB card.')
}
if ($lu.Count -eq 3 -and [int]($lu[2] -split '\.')[0] -lt 580) {
    $absents += 'Pilote'
    Dire alerte (T 'Pilote NVIDIA' 'NVIDIA driver') "$($lu[2]), $(T 'il en existe un plus récent' 'a newer one exists')" (T 'Rien à faire : Hermes OS le demande à Windows. Il marche aussi avec celui-ci, moins vite.' 'Nothing to do: Hermes OS asks Windows for it. It also works with this one, more slowly.')
}
if ($studio) { Dire studio oui '' }
# Quand Windows Update n'a rien : la page où le fabricant reconnaît la carte lui-même.
if ($absents) {
    Dire page (@{ NVIDIA = 'https://www.nvidia.com/en-us/software/nvidia-app/'; AMD = 'https://www.amd.com/en/support/download/drivers.html'; Intel = 'https://www.intel.com/content/www/us/en/support/detect.html' })[$carte.Marque] ''
}

$nomRam = T 'Mémoire' 'Memory'
if (-not $ram) { Dire alerte $nomRam (T 'non lue' 'not read') }
elseif ($ram -ge 16 -or $grand) { Dire ok $nomRam "$ram $Go" }
else { Dire alerte $nomRam "$ram $Go" (T 'Un petit modèle répondra ; les grands demandent 16 Go.' 'A small model will answer; large ones need 16 GB.') }

$libre = [math]::Floor((Get-PSDrive ($env:LOCALAPPDATA.Substring(0, 1))).Free / 1GB)
$max = $libre
# Les disques internes seulement : une clé USB retirée emporterait les modèles.
foreach ($d in [IO.DriveInfo]::GetDrives()) {
    if ($d.DriveType -ne 'Fixed' -or -not $d.IsReady) { continue }
    $place = [math]::Floor($d.AvailableFreeSpace / 1e9)
    Dire disque $d.Name $place
    if ($place -gt $max) { $max = $place }
}
$nomDisque = T 'Place sur le disque' 'Disk space'
# Mesuré sur un Windows neuf (2026-12-31) : programme 2 Go, Hermes Agent 10, WSL et Docker 10, petit modèle et voix 3. « 10 Go » s'arrêtait en route.
if ($libre -lt 25) { Dire bloque $nomDisque "$libre $Go $(T 'libres' 'free')" (T 'Libère au moins 25 Go, puis relance l''installation.' 'Free at least 25 GB, then run the installer again.') }
elseif ($max -lt 65) { Dire alerte $nomDisque "$max $Go $(T 'libres' 'free')" (T 'L''essentiel demande environ 65 Go, l''offre complète 75, le Studio 150.' 'Essential needs about 65 GB, Complete 75, the Studio 150.') }
else { Dire ok $nomDisque "$max $Go $(T 'libres' 'free')" }

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$muets = @('https://github.com', 'https://huggingface.co') | Where-Object {
    try { $null = Invoke-WebRequest $_ -Method Head -UseBasicParsing -TimeoutSec 15 -ErrorAction Stop; $false } catch { $true } }
if ($muets) { Dire bloque 'Internet' "$($muets -join ', ') $(T 'ne répond pas' 'does not answer')" (T 'Vérifie la connexion ou le pare-feu, puis relance l''installation.' 'Check the connection or the firewall, then run the installer again.') }
else {
    # Quelques secondes d'un vrai fichier de modèle : la durée affichée ensuite vient de cette connexion, pas d'une moyenne.
    $debit = 0
    try {
        $demande = [Net.HttpWebRequest]::Create('https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/main/LFM3-1.7B-Q8_0.gguf')
        $demande.UserAgent = 'installer'; $demande.Timeout = 10000; $demande.ReadWriteTimeout = 5000; $demande.AddRange(0, 60000000)
        $reponse = $demande.GetResponse(); $flux = $reponse.GetResponseStream(); $bloc = New-Object byte[] 262144; $recu = 0
        $montre = [Diagnostics.Stopwatch]::StartNew()
        while ($montre.Elapsed.TotalSeconds -lt 6 -and ($n = $flux.Read($bloc, 0, $bloc.Length)) -gt 0) { $recu += $n }
        $debit = [math]::Floor($recu / $montre.Elapsed.TotalSeconds)
        $demande.Abort(); $reponse.Close()
    } catch { }
    if ($debit -gt 0) {
        Dire debit ([math]::Min($debit, 2000000000))
        Dire ok 'Internet' "$("$([math]::Round($debit / 1e6, 1))" -replace '\.', (T ',' '.')) $(T 'Mo par seconde mesurés' 'MB per second measured')"
    } else { Dire ok 'Internet' (T 'les sites de téléchargement répondent' 'the download sites answer') }
}

foreach ($port in 3000, 8000) {
    $tenu = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($tenu -and -not (Get-ScheduledTask -TaskPath '\HermesOS\' -TaskName backend -ErrorAction SilentlyContinue)) {
        $qui = (Get-Process -Id $tenu.OwningProcess).ProcessName
        Dire bloque "Port $port" "$(T 'déjà pris par' 'already used by') $qui" "$(T 'Ferme' 'Close') $qui$(T ', puis relance l''installation.' ', then run the installer again.')"
    }
}
# WSL et Docker : ce que le paquet ne contient pas. Une fois un hyperviseur lancé, le processeur ne dit plus si le BIOS l'autorise.
$wsl = @()
& cmd.exe /c "wsl.exe --status >nul 2>&1"
if ($LASTEXITCODE -ne 0 -or (Get-CimInstance Win32_OptionalFeature -Filter "Name='VirtualMachinePlatform'").InstallState -ne 1) { $wsl += 'WSL' }  # il répond aussi sans la machine virtuelle dont Docker a besoin
if (-not (Test-Path (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'))) { $wsl += 'Docker' }
if ($wsl) {
    Dire alerte 'WSL, Docker' "$($wsl -join ', ') : $(T 'pas encore installé' 'not installed yet')" (T 'Installés juste avant Hermes OS : l''agent en a besoin. Windows demandera ton accord.' 'Installed right before Hermes OS: the agent needs them. Windows will ask for your approval.')
} else { Dire ok 'WSL, Docker' (T 'installés' 'installed') }
$absents = @($absents | Select-Object -Unique) + $wsl
if ($absents) { Dire outils ($absents -join ' ') }
if (-not (Get-CimInstance Win32_ComputerSystem).HypervisorPresent -and (Get-CimInstance Win32_Processor | Select-Object -First 1).VirtualizationFirmwareEnabled -eq $false) {
    Dire alerte (T 'Virtualisation' 'Virtualisation') (T 'éteinte dans le BIOS' 'turned off in the BIOS') (T 'Docker ne démarre pas sans elle : active « Intel VT-x » ou « AMD SVM » dans le BIOS de ce PC.' 'Docker does not start without it: turn on "Intel VT-x" or "AMD SVM" in this PC''s BIOS.')
}

# Sans la carte et la mémoire du modèle principal, les grosses formules téléchargent ce qui ne servira pas.
$conseil = 0
if ($grand -and $max -ge 65) { $conseil = if ($vram -ge 12 -and $max -ge 75) { 2 } else { 1 } }
Dire conseil $conseil
[IO.File]::WriteAllLines($Sortie, $lignes, (New-Object Text.UTF8Encoding $true))
exit 0
