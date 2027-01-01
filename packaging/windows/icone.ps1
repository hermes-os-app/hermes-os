# L'icône de Hermes OS près de l'horloge (Windows). Même menu que packaging/icone.py sous Linux.
# Lancée cachée par le raccourci du dossier Démarrage ; les services restent des tâches planifiées (\HermesOS\).
param([string]$Racine = (Split-Path (Split-Path $PSScriptRoot)))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
# La langue de Windows, comme la fenêtre d'installation.
$fr = (Get-UICulture).TwoLetterISOLanguageName -eq 'fr'
function T([string]$a, [string]$b) { if ($fr) { $a } else { $b } }
$premiere = $false
$verrou = New-Object System.Threading.Mutex($true, 'Local\HermesOS.Icone', [ref]$premiere)
if (-not $premiere) { exit 0 }

$python = Join-Path $Racine 'outils\python\pythonw.exe'
function Lancer([string]$arguments) { Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $Racine }
function Services([string]$verbe) {
  foreach ($s in 'backend', 'frontend', 'petits-modeles') {
    if ($verbe -eq 'start') { Start-ScheduledTask -TaskPath '\HermesOS\' -TaskName $s -ErrorAction SilentlyContinue }
    else { Stop-ScheduledTask -TaskPath '\HermesOS\' -TaskName $s -ErrorAction SilentlyContinue }
  }
}

$icone = New-Object System.Windows.Forms.NotifyIcon
$icone.Icon = New-Object System.Drawing.Icon((Join-Path $Racine 'packaging\windows\habillage\hermes-os.ico'), 16, 16)
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$dit = $menu.Items.Add('Hermes OS'); $dit.Enabled = $false
[void]$menu.Items.Add('-')
$ouvrir = $menu.Items.Add((T 'Ouvrir Hermes OS' 'Open Hermes OS')); $ouvrir.add_Click({ Lancer '-m installer.fenetre' })
$rapide = $menu.Items.Add((T 'Question rapide' 'Quick question')); $rapide.add_Click({ Lancer 'packaging\rapide.py' })
[void]$menu.Items.Add('-')
$demarrer = $menu.Items.Add((T 'Démarrer' 'Start')); $demarrer.add_Click({ Services 'start' })
$arreter = New-Object System.Windows.Forms.ToolStripMenuItem (T 'Arrêter' 'Stop')
$oui = $arreter.DropDownItems.Add((T "Oui, arrêter : les travaux en cours s'interrompent" 'Yes, stop: running work is interrupted')); $oui.add_Click({ Services 'stop' })
[void]$menu.Items.Add($arreter)
[void]$menu.Items.Add('-')
$retirer = $menu.Items.Add((T 'Retirer cette icône' 'Remove this icon')); $retirer.add_Click({ $icone.Visible = $false; [System.Windows.Forms.Application]::Exit() })
$icone.ContextMenuStrip = $menu
$icone.add_DoubleClick({ Lancer '-m installer.fenetre' })

# Une connexion locale, sans attendre : interroger la page figerait le menu pendant un démarrage.
function Repond {
  $c = New-Object System.Net.Sockets.TcpClient
  try { return $c.ConnectAsync('127.0.0.1', 8000).Wait(400) } catch { return $false } finally { $c.Dispose() }
}
# « Ton premier modèle est prêt », une seule fois : lu dans l'état de l'installation, écrit après un vrai essai du modèle.
$donnees = if ($env:HERMES_DATA_DIR) { $env:HERMES_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'HermesOS' }
$vu = Join-Path $donnees 'config\premier-modele-dit.txt'
function Annoncer {
  if (Test-Path $vu) { return }
  try { $r = (Get-Content (Join-Path $donnees 'config\installation.json') -Raw -Encoding UTF8 | ConvertFrom-Json).resultats } catch { return }
  if (-not ($r.base.ok -or $r.principal.ok)) { return }
  Set-Content -Path $vu -Value (Get-Date -Format s)
  $icone.ShowBalloonTip(10000, 'Hermes OS', (T 'Ton premier modèle est prêt : tu peux lui parler.' 'Your first model is ready: you can talk to it.'), [System.Windows.Forms.ToolTipIcon]::None)
}
$icone.add_BalloonTipClicked({ Lancer '-m installer.fenetre' })
function Relire {
  # Désinstallé pendant qu'elle tournait : elle s'en va d'elle-même.
  if (-not (Test-Path (Join-Path $Racine 'installer'))) { $icone.Visible = $false; [System.Windows.Forms.Application]::Exit(); return }
  $marche = Repond
  $dit.Text = if ($marche) { T 'Hermes OS est prêt' 'Hermes OS is ready' } else { T 'Hermes OS est arrêté' 'Hermes OS is stopped' }
  $icone.Text = $dit.Text
  if ($icone.Visible) { Annoncer }
  $demarrer.Visible = -not $marche; $arreter.Visible = $marche; $rapide.Enabled = $marche
}
$minuteur = New-Object System.Windows.Forms.Timer
$minuteur.Interval = 15000; $minuteur.add_Tick({ Relire }); $minuteur.Start()
Relire
$icone.Visible = $true
[System.Windows.Forms.Application]::Run()
$icone.Dispose(); $verrou.ReleaseMutex()
