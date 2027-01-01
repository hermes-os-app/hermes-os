; Le paquet d'installation Windows. Compilé par .github/workflows/windows.yml :
;     iscc /DSource=<dossier assemblé> /DVersion=2026.12.23 HermesOS.iss
; Pour l'utilisateur courant seulement : ni droits d'administration, ni service système.

#ifndef Version
  #define Version "0"
#endif

[Setup]
AppId={{6C1B6A0E-6E0B-4B7E-9A53-3E3C0A6D7F21}
AppName=Hermes OS
AppVersion={#Version}
; Lue par `backend/maj/exe.py` sur un `.exe` reçu à la main.
VersionInfoVersion={#Version}
VersionInfoProductName=Hermes OS
DefaultDirName={localappdata}\Programs\HermesOS
DisableProgramGroupPage=yes
; Dossier fixe : la désinstallation efface les sous-dossiers de Hermes OS, jamais un dossier choisi au hasard.
DisableDirPage=yes
DefaultGroupName=Hermes OS
PrivilegesRequired=lowest
; Windows analyse le fichier une trentaine de secondes avant d'ouvrir la première fenêtre : un second double-clic lançait deux installations (2027-01-01).
SetupMutex=HermesOSInstallation
; Setup refuse de suivre les jonctions depuis Inno Setup 6.7, et le transmet aux programmes qu'il lance quand il n'est pas administrateur :
; l'installation de Hermes Agent, qui en crée, échouait (2026-12-28). Rien ici n'écrit dans un dossier partagé entre utilisateurs.
#if Ver >= 0x06070100
RedirectionGuard=no
#endif
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputBaseFilename=HermesOS-Installation
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=4
SetupLogging=yes
; L'habillage « Braise » du cockpit. Images et icône : habillage/dessiner.py.
WizardStyle=modern dark includetitlebar hidebevels
#if FileExists(SourcePath + "habillage\braise.vsf")
; Fabriqué juste avant par habillage/braise.py ; absent, l'accent reste bleu.
WizardStyleFile=habillage\braise.vsf
#endif
WizardBackColor=#0d0908
WizardImageBackColor=#0d0908
WizardSmallImageBackColor=none
WizardImageFile=habillage\cote-164.png,habillage\cote-202.png,habillage\cote-269.png,habillage\cote-336.png,habillage\cote-403.png
WizardSmallImageFile=habillage\petite-58.png,habillage\petite-77.png,habillage\petite-97.png,habillage\petite-116.png,habillage\petite-143.png
SetupIconFile=habillage\hermes-os.ico
UninstallDisplayIcon={app}\packaging\windows\habillage\hermes-os.ico
DisableWelcomePage=no
CloseApplications=no

[Languages]
; La langue de Windows décide. L'anglais d'abord : c'est la première qui sert à toutes les autres.
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
fr.Rapide=Question rapide
en.Rapide=Quick question
fr.Studio=Ouvrir le Studio
en.Studio=Open the Studio
fr.Guide=Guide d'essai
en.Guide=Trial guide
fr.GuideFichier=LISEZ-MOI.txt
en.GuideFichier=README-EN.txt
fr.Reparer=Réparer
en.Reparer=Repair
fr.Rapport=Rapport pour le support
en.Rapport=Support report
fr.Desinstaller=Désinstaller Hermes OS
en.Desinstaller=Uninstall Hermes OS

[Messages]
fr.WelcomeLabel1=Installer Hermes OS
fr.WelcomeLabel2=L'assistant privé qui agit, et prouve ce qu'il a fait. Il tourne sur ton PC, sans abonnement.%n%nLe cockpit s'ouvre dans 10 à 20 minutes. Les modèles se téléchargent ensuite, pendant que tu t'en sers.
fr.FinishedHeadingLabel=Hermes OS est prêt
fr.FinishedLabel=Il s'ouvre dans sa propre fenêtre.%n%nLes modèles choisis continuent d'arriver : leur avancement est dans Garde, Services, « État de l'installation ».
fr.FinishedLabelNoIcons=Il s'ouvre dans sa propre fenêtre.
fr.FinishedRestartLabel=Dernière étape : redémarrer Windows, pour finir de poser Docker.%n%nEnsuite, ouvre Hermes OS depuis le bureau. Ce qui se télécharge reprend tout seul.
fr.YesRadio=&Redémarrer maintenant
fr.NoRadio=Je redémarrerai plus &tard
fr.ClickNext=
fr.WizardReady=Tout est prêt
fr.ReadyLabel1=Compte 10 à 20 minutes, et laisse cette fenêtre ouverte.
fr.ReadyLabel2a=
fr.ReadyLabel2b=
fr.WizardInstalling=Installation
fr.InstallingLabel=Cinq étapes, puis le cockpit s'ouvre.
fr.ConfirmUninstall=Retirer Hermes OS de ce PC ?%n%nTu choisiras ensuite de garder ou non tes conversations, ta mémoire et tes modèles.
fr.WizardUninstalling=Désinstallation
fr.UninstallStatusLabel=Tes données restent là jusqu'à ta réponse.
fr.StatusUninstalling=Hermes OS s'en va…
fr.UninstalledAll=Hermes OS est retiré de ce PC.
fr.UninstalledMost=Hermes OS est retiré de ce PC. Quelques fichiers encore utilisés restent dans son dossier, que tu peux effacer.
fr.ExitSetupMessage=L'installation n'est pas finie.%n%nTu pourras relancer ce fichier plus tard. Quitter ?
fr.ClickFinish=
en.WelcomeLabel1=Install Hermes OS
en.WelcomeLabel2=The private assistant that acts, and proves what it did. It runs on your PC, with no subscription.%n%nThe cockpit opens in 10 to 20 minutes. The models download afterwards, while you use it.
en.FinishedHeadingLabel=Hermes OS is ready
en.FinishedLabel=It opens in its own window.%n%nThe models you chose keep arriving: follow them in Guard, Services, "Install status".
en.FinishedLabelNoIcons=It opens in its own window.
en.FinishedRestartLabel=Last step: restart Windows, to finish setting up Docker.%n%nThen open Hermes OS from the desktop. Downloads resume on their own.
en.YesRadio=&Restart now
en.NoRadio=I will restart &later
en.ClickNext=
en.WizardReady=Everything is ready
en.ReadyLabel1=Allow 10 to 20 minutes, and leave this window open.
en.ReadyLabel2a=
en.ReadyLabel2b=
en.WizardInstalling=Installing
en.InstallingLabel=Five steps, then the cockpit opens.
en.ConfirmUninstall=Remove Hermes OS from this PC?%n%nYou will then choose whether to keep your conversations, memory and models.
en.WizardUninstalling=Uninstalling
en.UninstallStatusLabel=Your data stays until you answer.
en.StatusUninstalling=Removing Hermes OS…
en.UninstalledAll=Hermes OS has been removed from this PC.
en.UninstalledMost=Hermes OS has been removed from this PC. A few files still in use remain in its folder; you can delete it.
en.ExitSetupMessage=The installation is not finished.%n%nYou can run this file again later. Quit?
en.ClickFinish=

[Files]
Source: "controle.ps1"; Flags: dontcopy
Source: "outils.ps1"; Flags: dontcopy
Source: "habillage\*.ttf"; Flags: dontcopy
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Registry]
; Au premier lancement de Docker, Windows ouvrait par-dessus Hermes OS une page « Bienvenue dans WSL » qui ne demande rien (2027-01-01).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Lxss"; ValueType: dword; ValueName: "OOBEComplete"; ValueData: 1; Flags: createvalueifdoesntexist

[InstallDelete]
; Quatre entrées remplacées par l'écran « État de l'installation » ; une version d'avant les a posées.
Type: files; Name: "{group}\Choisir les modèles.lnk"
Type: files; Name: "{group}\Installer Qwen4 35B (carte NVIDIA).lnk"
Type: files; Name: "{group}\Préparer l'Atelier (Docker).lnk"
Type: files; Name: "{group}\Installer le Studio.lnk"
; Le cockpit est livré entier. Un fichier resté d'une version d'avant change l'empreinte de ses sources, et l'installation le reconstruit alors
; avec des outils que le paquet ne livre pas.
Type: files; Name: "{app}\frontend\next.config.ts"
Type: filesandordirs; Name: "{app}\frontend\src"
Type: filesandordirs; Name: "{app}\frontend\.next"
Type: filesandordirs; Name: "{app}\frontend\node_modules"

[Icons]
Name: "{group}\Hermes OS"; Filename: "{app}\outils\python\pythonw.exe"; Parameters: "-m installer.fenetre"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
; La barre rapide : Ctrl + Alt + H (Windows lit la touche sur ce raccourci), et « Envoyer vers » du clic droit.
Name: "{group}\{cm:Rapide}"; Parameters: "packaging\rapide.py"; HotKey: "ctrl+alt+h"; Filename: "{app}\outils\python\pythonw.exe"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{usersendto}\Hermes"; Parameters: """{app}\packaging\rapide.py"" fichier"; Filename: "{app}\outils\python\pythonw.exe"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
; L'icône près de l'horloge, au démarrage de la session.
Name: "{userstartup}\Hermes OS"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\packaging\windows\icone.ps1"""; WorkingDir: "{app}"; Flags: runminimized; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{group}\{cm:Studio}"; Filename: "{app}\packaging\windows\hermes-os.cmd"; Parameters: "studio"; Flags: runminimized; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{group}\{cm:Guide}"; Filename: "{app}\packaging\windows\{cm:GuideFichier}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{group}\{cm:Reparer}"; Filename: "{app}\packaging\windows\hermes-os.cmd"; Parameters: "reparer"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{group}\{cm:Rapport}"; Filename: "{app}\packaging\windows\hermes-os.cmd"; Parameters: "rapport"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{group}\{cm:Desinstaller}"; Filename: "{uninstallexe}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"
Name: "{userdesktop}\Hermes OS"; Filename: "{app}\outils\python\pythonw.exe"; Parameters: "-m installer.fenetre"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\windows\habillage\hermes-os.ico"

[UninstallRun]
Filename: "{app}\outils\python\python.exe"; Parameters: "-m installer desinstaller --oui"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "taches"

[UninstallDelete]
; Ce que l'installation a fabriqué dans son propre dossier. Les données et les modèles sont ailleurs, et restent.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\config"
Type: filesandordirs; Name: "{app}\frontend"
Type: filesandordirs; Name: "{app}\installer"
Type: filesandordirs; Name: "{app}\integrations"
Type: filesandordirs; Name: "{app}\mobile"
Type: filesandordirs; Name: "{app}\outils"
Type: filesandordirs; Name: "{app}\packaging"
Type: filesandordirs; Name: "{app}\roues"
Type: filesandordirs; Name: "{app}\scripts"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\data"
Type: files; Name: "{app}\.env"
Type: files; Name: "{app}\installation*.log"
Type: dirifempty; Name: "{app}"

[Code]
var
  Controle, Licences: TOutputMsgMemoWizardPage;
  Choix: TInputOptionWizardPage;
  Disque: TInputDirWizardPage;
  Piste, Braise: TBitmapImage;
  Rate, Studio, Redemarrer, OutilsRates: Boolean;
  // Ce que `controle.ps1` n'a pas trouvé, parmi « Pilote », « WSL » et « Docker ».
  OutilsAbsents, PageDuPilote: String;
  // Mesurés par `controle.ps1` : octets par seconde, formule conseillée, disques fixes et leur place en Go.
  Debit, Conseil, LibreMax: Integer;
  Disques: TArrayOfString;
  // Retenus avant que la désinstallation n'efface leurs fichiers.
  DossierModeles: String;
  AgentANous: Boolean;

const
  // Couleurs Windows : bleu, vert, rouge.
  COULEUR_BRAISE = $266AFF;
  COULEUR_PISTE = $1B1F2A;
  POLICE_PRIVEE = $10;
  // Le nom est fixe : la désinstallation n'efface qu'un dossier qui le porte.
  NOM_MODELES = 'HermesOS-modeles';

function T(Francais, Anglais: String): String;
begin
  if ActiveLanguage = 'fr' then
    Result := Francais
  else
    Result := Anglais;
end;

// Ce que chaque formule télécharge, puis la place libre qu'elle demande, en Go.
function Poids(Formule: Integer): Integer;
begin
  case Formule of
    0: Result := 3;
    1: Result := 38;
    2: Result := 45;
    3: Result := 111;
  else
    Result := 0;
  end;
end;

function Place(Formule: Integer): Integer;
begin
  case Formule of
    1: Result := 65;
    2: Result := 75;
    3: Result := 150;
  else
    Result := 25;
  end;
end;

function Duree(Go: Integer): String;
var
  Minutes: Integer;
begin
  Result := '';
  if (Debit <= 0) or (Go = 0) then
    exit;
  Minutes := Round(Go * 1000000000.0 / Debit / 60.0);
  if Minutes < 2 then
    Minutes := 2;
  if Minutes < 90 then
    Result := T(', environ ', ', about ') + IntToStr(Minutes) + ' min'
  else
    Result := T(', environ ', ', about ') + IntToStr((Minutes + 30) div 60) + ' h';
end;

function AddFontResourceEx(Nom: String; Drapeaux: Cardinal; Reserve: Integer): Integer;
  external 'AddFontResourceExW@gdi32.dll stdcall setuponly';
function RemoveFontResourceEx(Nom: String; Drapeaux: Cardinal; Reserve: Integer): Boolean;
  external 'RemoveFontResourceExW@gdi32.dll stdcall setuponly';

// Les polices du cockpit, pour cette fenêtre seulement : rien n'est installé dans Windows. Absentes, Windows garde les siennes.
procedure Police(Fichier: String);
begin
  ExtractTemporaryFile(Fichier);
  AddFontResourceEx(ExpandConstant('{tmp}\') + Fichier, POLICE_PRIVEE, 0);
end;

procedure DeinitializeSetup;
begin
  RemoveFontResourceEx(ExpandConstant('{tmp}\barlow-400.ttf'), POLICE_PRIVEE, 0);
  RemoveFontResourceEx(ExpandConstant('{tmp}\barlow-600.ttf'), POLICE_PRIVEE, 0);
  RemoveFontResourceEx(ExpandConstant('{tmp}\chakra-petch-600.ttf'), POLICE_PRIVEE, 0);
end;

function Bande(Couleur: TColor): TBitmapImage;
var
  R: TRect;
begin
  Result := TBitmapImage.Create(WizardForm);
  Result.Parent := WizardForm.InstallingPage;
  Result.SetBounds(WizardForm.ProgressGauge.Left, WizardForm.ProgressGauge.Top, WizardForm.ProgressGauge.Width, ScaleY(6));
  Result.Anchors := [akLeft, akTop, akRight];
  R.Right := 8;
  R.Bottom := 8;
  Result.Bitmap.Width := 8;
  Result.Bitmap.Height := 8;
  Result.Bitmap.Canvas.Brush.Color := Couleur;
  Result.Bitmap.Canvas.FillRect(R);
  Result.Stretch := True;
end;

// La copie des fichiers prend le premier quart, les cinq étapes le reste.
procedure Avancer(Pourcent: Integer);
begin
  if Braise <> nil then
    Braise.Width := Piste.Width * Pourcent div 100;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
begin
  if MaxProgress > 0 then
    Avancer(Round(25.0 * CurProgress / MaxProgress));
end;

// Le texte enrichi n'a que l'ASCII : le reste s'écrit par son numéro.
function Rtf(Texte: String): String;
var
  I: Integer;
begin
  Result := '';
  for I := 1 to Length(Texte) do
    if Ord(Texte[I]) > 127 then
      Result := Result + '\u' + IntToStr(Ord(Texte[I])) + '?'
    else if (Texte[I] = '\') or (Texte[I] = '{') or (Texte[I] = '}') then
      Result := Result + '\' + Texte[I]
    else
      Result := Result + Texte[I];
end;

procedure Montrer(Page: TOutputMsgMemoWizardPage; Corps: String);
begin
  Page.RichEditViewer.RTFText := '{\rtf1\ansi\deff0{\fonttbl{\f0 Barlow;}{\f1 Barlow SemiBold;}}'
    + '{\colortbl;\red230\green216\blue207;\red216\green180\blue90;\red255\green176\blue58;\red255\green92\blue70;\red168\green153\blue143;}'
    + '\f0\fs20\cf1 ' + Corps + '}';
end;

function Licence(Nom, Texte: String): String;
begin
  Result := '\pard\sa70{\f1 ' + Rtf(Nom) + '}{\cf5\line ' + Rtf(Texte) + '}\par ';
end;

// La ligne de commande (`install.ps1`) : aucune page à cliquer, mais les mêmes contrôles et les mêmes outils.
function DepuisLeTerminal: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:outils|}') = '1');
end;

function Controler: Boolean; forward;

function SetEnvironmentVariable(Nom: String; Valeur: Longword): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall setuponly';

// Ouvert depuis PowerShell 7, l'assistant lègue ses dossiers de modules au PowerShell de Windows, qui n'y trouve plus `Get-AuthenticodeSignature` :
// la signature de Docker ne se vérifiait pas, et Docker n'était pas posé (2027-01-01). Effacée, la variable se refait toute seule.
function InitializeSetup: Boolean;
begin
  SetEnvironmentVariable('PSModulePath', 0);
  Result := True;
end;

// Le pilote de la carte, WSL et Docker avant Hermes OS (`outils.ps1`). Un refus ou un échec n'arrête rien : « État de l'installation » le proposera encore.
procedure InstallerLesOutils;
var
  Code, I: Integer;
  Lignes: TArrayOfString;
  Sortie: String;
begin
  Redemarrer := False;
  OutilsRates := False;
  // Toutes les formules, « Commencer léger » comprise : l'agent s'y ajoute ensuite, et un PC neuf doit déjà avoir ce qu'il lui faut (demande de
  // l'opérateur, 2026-12-31). Une mise à jour silencieuse ne demande rien ; `install.ps1`, lui, les demande (`/outils=1`).
  if (WizardSilent and not DepuisLeTerminal) or (OutilsAbsents = '') then
    exit;
  ExtractTemporaryFile('outils.ps1');
  Sortie := ExpandConstant('{tmp}\outils.txt');
  if not ShellExec('runas', 'powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\outils.ps1') + '" -Sortie "' + Sortie
    + '" -Langue ' + ActiveLanguage + ' -Manque "' + OutilsAbsents + '" -Compte "' + GetEnv('USERDOMAIN') + '\' + GetUserNameString + '"', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then begin
    Log('outils refuses ou non lances, code ' + IntToStr(Code));
    OutilsRates := True;
    exit;
  end;
  // Sans cela, Docker ouvre à chaque démarrage une fenêtre en anglais qui demande un compte ; il n'en faut pas.
  if not FileExists(ExpandConstant('{userappdata}\Docker\settings-store.json')) and ForceDirectories(ExpandConstant('{userappdata}\Docker')) then
    SaveStringToFile(ExpandConstant('{userappdata}\Docker\settings-store.json'),
      '{"AutoStart": true, "OpenUIOnStartupDisabled": true, "DisplayedOnboarding": true, "AnalyticsEnabled": false}', False);
  if LoadStringsFromFile(Sortie, Lignes) then
    for I := 0 to GetArrayLength(Lignes) - 1 do begin
      Log('outils ' + Lignes[I]);
      if ((Pos('introuvable|pilote', Lignes[I]) > 0) or (Pos('echec|pilote', Lignes[I]) > 0)) and (PageDuPilote <> '') then
        if MsgBox(T('Windows n''a pas trouvé de pilote plus récent pour ta carte graphique. Ouvrir la page officielle du fabricant ?' + #13#10#13#10
          + 'Installe le pilote qu''elle propose, puis reviens ici : l''installation attend.',
          'Windows found no newer driver for your graphics card. Open the maker''s official page?' + #13#10#13#10
          + 'Install the driver it offers, then come back here: the installation is waiting.'), mbConfirmation, MB_YESNO) = IDYES then begin
          ShellExec('open', PageDuPilote, '', '', SW_SHOWNORMAL, ewNoWait, Code);
          MsgBox(T('Clique sur OK quand le pilote est installé.', 'Click OK once the driver is installed.'), mbInformation, MB_OK);
        end;
      if Pos('redemarrer|', Lignes[I]) > 0 then
        Redemarrer := True;
      if (Pos('echec|wsl', Lignes[I]) > 0) or (Pos('echec|docker', Lignes[I]) > 0) then
        OutilsRates := True;
    end
  else
    OutilsRates := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  // Par-dessus une version en marche, Windows refuserait de remplacer les fichiers ouverts.
  Exec('schtasks.exe', '/end /tn "\HermesOS\backend"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec('schtasks.exe', '/end /tn "\HermesOS\frontend"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec('schtasks.exe', '/end /tn "\HermesOS\petits-modeles"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec('schtasks.exe', '/end /tn "\HermesOS\comfyui"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
  if DepuisLeTerminal and not Controler then begin
    Result := T('Ce PC ne peut pas recevoir Hermes OS. Lance l''installeur HermesOS-Installation.exe : sa page « Ton PC » dit pourquoi.',
      'This PC cannot receive Hermes OS. Run the HermesOS-Installation.exe installer: its "Your PC" page says why.');
    exit;
  end;
  InstallerLesOutils;
end;

function NeedRestart: Boolean;
begin
  Result := Redemarrer;
end;

function Morceau(var Ligne: String): String;
var
  I: Integer;
begin
  I := Pos('|', Ligne);
  if I = 0 then
    I := Length(Ligne) + 1;
  Result := Copy(Ligne, 1, I - 1);
  Delete(Ligne, 1, I);
end;

procedure InitializeWizard;
var
  I: Integer;
begin
  Conseil := -1;
  if not WizardSilent then begin
    Police('barlow-400.ttf');
    Police('barlow-600.ttf');
    Police('chakra-petch-600.ttf');
    WizardForm.Font.Name := 'Barlow';
    WizardForm.Font.Size := 10;
    WizardForm.WelcomeLabel1.Font.Name := 'Chakra Petch SemiBold';
    WizardForm.FinishedHeadingLabel.Font.Name := 'Chakra Petch SemiBold';
    WizardForm.PageNameLabel.Font.Name := 'Chakra Petch SemiBold';
    WizardForm.PageNameLabel.Font.Size := 13;
    WizardForm.PageNameLabel.SetBounds(ScaleX(24), ScaleY(8), WizardForm.PageNameLabel.Width, ScaleY(24));
    WizardForm.PageDescriptionLabel.SetBounds(ScaleX(24), ScaleY(34), WizardForm.PageDescriptionLabel.Width + WizardForm.PageDescriptionLabel.Left - ScaleX(24),
      WizardForm.PageDescriptionLabel.Height);
    Piste := Bande(COULEUR_PISTE);
    Braise := Bande(COULEUR_BRAISE);
    Avancer(0);
    WizardForm.ProgressGauge.Visible := False;
    // Sans retour à la ligne, le nom de la formule sortait du cadre.
    WizardForm.ReadyMemo.WordWrap := True;
    WizardForm.ReadyMemo.ScrollBars := ssVertical;
  end;
  Controle := CreateOutputMsgMemoPage(wpWelcome, T('Ton PC', 'Your PC'), T('Ce que Hermes OS y trouve, avant d''installer quoi que ce soit.',
    'What Hermes OS finds, before installing anything.'), '', '');
  Choix := CreateInputOptionPage(Controle.ID, T('Que veux-tu installer ?', 'What do you want to install?'),
    T('Le cockpit s''ouvre dans 10 à 20 minutes, les modèles suivent.', 'The cockpit opens in 10 to 20 minutes, the models follow.'),
    T('Tout peut s''ajouter ou se retirer plus tard dans Garde, Services, « État de l''installation ».',
      'Everything can be added or removed later in Guard, Services, "Install status".'), True, False);
  for I := 0 to 4 do
    Choix.Add(' ');
  Choix.SelectedValueIndex := 0;
  Disque := CreateInputDirPage(Choix.ID, T('Où ranger les modèles ?', 'Where should the models go?'),
    T('Ils prennent beaucoup de place : choisis le disque qui en a.', 'They take a lot of space: pick a drive that has it.'),
    T('Le programme, tes conversations et ta mémoire restent sur le disque de Windows.', 'The program, your conversations and memory stay on the Windows drive.'),
    False, '');
  Disque.Add('');
  Licences := CreateOutputMsgMemoPage(Disque.ID, 'Licences', T('Continuer, c''est accepter celles de ce que tu as choisi.',
    'Continuing means accepting those of what you chose.'), '', '');
end;

function DossierParDefaut: String;
begin
  Result := ExpandConstant('{localappdata}\HermesOS\modeles');
end;

// « D:\ » devient « D:\HermesOS-modeles ».
function DossierChoisi: String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(Disque.Values[0]));
  if (CompareText(Result, DossierParDefaut) <> 0) and (CompareText(ExtractFileName(Result), NOM_MODELES) <> 0) then
    Result := AddBackslash(Result) + NOM_MODELES;
end;

function DejaInstalle: Boolean;
begin
  Result := DirExists(DossierParDefaut) or FileExists(ExpandConstant('{localappdata}\HermesOS\config\emplacement.env'));
end;

function LibreSur(Dossier: String): Integer;
var
  Libre, Total: Int64;
begin
  Result := -1;
  if GetSpaceOnDisk64(AddBackslash(ExtractFileDrive(Dossier)), Libre, Total) then
    Result := Libre div 1000000000;
end;

// Le conseil, la taille et la durée de chaque formule, d'après ce que le contrôle a mesuré.
procedure Conseiller;
var
  I: Integer;
  Nom, Refus: String;
begin
  for I := 0 to 4 do begin
    case I of
      0: Nom := T('Commencer léger : un petit modèle et la voix, puis Hermes OS propose ceux qui vont à ton PC', 'Start light: a small model and voice, then Hermes OS suggests the ones that fit your PC');
      1: Nom := T('Essentiel : Dialogue, Atelier, mémoire, lecture de documents, voix', 'Essential: Dialogue, Workshop, memory, document reading, voice');
      2: Nom := T('Complet : en plus, les images comprises, Obsidian et Graphify', 'Complete: plus image understanding, Obsidian and Graphify');
      3: Nom := T('Avec Studio : en plus, créer des images', 'With Studio: plus creating images');
      4: Nom := T('Rien pour l''instant : je choisirai dans Hermes OS', 'Nothing for now: I will choose in Hermes OS');
    end;
    Refus := '';
    if (I = 3) and not Studio then
      Refus := T('demande une carte NVIDIA RTX ou AMD Radeon RX 6000 et plus, de 8 Go', 'needs an NVIDIA RTX or AMD Radeon RX 6000 or newer, with 8 GB')
    else if (I < 4) and (LibreMax > 0) and (LibreMax < Place(I)) then
      Refus := T('demande ', 'needs ') + IntToStr(Place(I)) + T(' Go libres', ' GB free');
    if I < 4 then
      Nom := Nom + ' (' + IntToStr(Poids(I)) + T(' Go', ' GB') + Duree(Poids(I)) + ')';
    if Refus <> '' then
      Nom := Nom + T(' : ', ': ') + Refus
    else if I = Conseil then
      Nom := Nom + T(' · conseillé pour ton PC', ' · recommended for your PC');
    Choix.CheckListBox.ItemCaption[I] := Nom;
    Choix.CheckListBox.ItemEnabled[I] := Refus = '';
  end;
end;

function Controler: Boolean;
var
  Code, I: Integer;
  Lignes: TArrayOfString;
  Ligne, Etat, Nom, Mesure, Etiquette, Texte: String;
begin
  Result := True;
  ExtractTemporaryFile('controle.ps1');
  if not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\controle.ps1') + '" -Sortie "'
    + ExpandConstant('{tmp}\controle.txt') + '" -Langue ' + ActiveLanguage, '', SW_HIDE, ewWaitUntilTerminated, Code)
    or not LoadStringsFromFile(ExpandConstant('{tmp}\controle.txt'), Lignes) then begin
    Montrer(Controle, Rtf(T('Le contrôle n''a pas pu se faire. L''installation peut continuer.', 'The check could not run. The installation can continue.')));
    exit;
  end;
  Texte := '';
  SetArrayLength(Disques, 0);
  Studio := False;
  OutilsAbsents := '';
  PageDuPilote := '';
  LibreMax := 0;
  for I := 0 to GetArrayLength(Lignes) - 1 do begin
    Ligne := Lignes[I];
    Etat := Morceau(Ligne);
    Nom := Morceau(Ligne);
    Mesure := Morceau(Ligne);
    // Les mesures qui ne s'affichent pas : elles servent à la page suivante.
    if (Etat = 'debit') or (Etat = 'conseil') or (Etat = 'studio') or (Etat = 'page') or (Etat = 'disque') or (Etat = 'outils') then begin
      Log('controle ' + Etat + ' ' + Nom + ' ' + Mesure);
      if Etat = 'debit' then
        Debit := StrToIntDef(Nom, 0)
      else if Etat = 'conseil' then
        Conseil := StrToIntDef(Nom, -1)
      else if Etat = 'studio' then
        Studio := True
      else if Etat = 'page' then
        PageDuPilote := Nom
      else if Etat = 'outils' then
        OutilsAbsents := Nom
      else begin
        SetArrayLength(Disques, GetArrayLength(Disques) + 1);
        Disques[GetArrayLength(Disques) - 1] := Nom;
        if StrToIntDef(Mesure, 0) > LibreMax then
          LibreMax := StrToIntDef(Mesure, 0);
      end;
      continue;
    end;
    if Etat = 'ok' then
      Etiquette := '\cf2 ' + T('Bon', 'Good')
    else if Etat = 'bloque' then begin
      Etiquette := '\cf4 ' + Rtf(T('À régler', 'To fix'));
      Result := False;
    end else
      Etiquette := '\cf3 ' + T('Attention', 'Warning');
    Texte := Texte + '\pard\li1400\fi-1400\tx1400\sa90{\f1' + Etiquette + '}\tab{\f1 ' + Rtf(Nom) + '}  ' + Rtf(Mesure);
    if Ligne <> '' then
      Texte := Texte + '{\cf5\line ' + Rtf(Ligne) + '}';
    Texte := Texte + '\par ';
    Log('controle ' + Etat + ' ' + Nom + ' ' + Mesure);
  end;
  Montrer(Controle, Texte);
end;

// Le disque de Windows s'il suffit, sinon celui qui a le plus de place.
function DossierPropose: String;
var
  I, Mieux: Integer;
begin
  Result := DossierParDefaut;
  if LibreSur(Result) >= Place(Choix.SelectedValueIndex) then
    exit;
  Mieux := LibreSur(Result);
  for I := 0 to GetArrayLength(Disques) - 1 do
    if LibreSur(Disques[I]) > Mieux then begin
      Mieux := LibreSur(Disques[I]);
      Result := AddBackslash(Disques[I]) + NOM_MODELES;
    end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Texte: String;
  Formule: Integer;
begin
  if WizardSilent then
    exit;
  if CurPageID = Controle.ID then begin
    Montrer(Controle, Rtf(T('Contrôle en cours, une dizaine de secondes…', 'Checking, about ten seconds…')));
    WizardForm.NextButton.Enabled := False;
    WizardForm.Refresh;
    WizardForm.NextButton.Enabled := Controler;
  end;
  if CurPageID = Choix.ID then begin
    Conseiller;
    if not Choix.CheckListBox.ItemEnabled[Choix.SelectedValueIndex] then
      Choix.SelectedValueIndex := 0;
  end;
  if (CurPageID = Disque.ID) and (Disque.Values[0] = '') then
    Disque.Values[0] := DossierPropose;
  if CurPageID = Licences.ID then begin
    // Docker est posé avec toutes les formules, « Rien pour l'instant » comprise, et sa licence acceptée au passage : elle se lit donc toujours ici.
    Texte := Licence('Hermes Agent', 'MIT')
      + Licence('Docker Desktop', T('Gratuit pour un usage personnel ; Windows demandera ton accord', 'Free for personal use; Windows will ask for your consent'));
    Formule := Choix.SelectedValueIndex;
    if Formule = 4 then
      Formule := -1;
    if Formule >= 0 then
      Texte := Texte + Licence('LFM3 1.7B', T('LFM Open License 1.0, gratuite sous 10 millions de dollars de chiffre d''affaires annuel',
        'LFM Open License 1.0, free under 10 million dollars of annual revenue'))
      + Licence('Whisper', 'MIT') + Licence('Pocket TTS (Kyutai)', 'CC-BY-4.0');
    if Formule >= 1 then
      Texte := Texte + Licence('Qwen4 35B, Bonsai 2.5, Granite Embedding, Qwen3-Reranker, LightOnOCR-2, GLiNER2.5-Decide', 'Apache-2.0');
    if Formule >= 2 then
      Texte := Texte + Licence('WeVisOne-VL 4B', 'Apache-2.0') + Licence('Obsidian', T('Gratuit', 'Free')) + Licence('Graphify', 'MIT');
    if Formule >= 3 then
      Texte := Texte + Licence('Krea 2', 'Krea 2 Community') + Licence('ComfyUI', 'GPL-3.0');
    Montrer(Licences, Texte + '\pard\sb120 ' + Rtf(T('Le lien de chaque licence est dans Garde, Services, « État de l''installation ».',
        'Each licence link is in Guard, Services, "Install status".')) + '\par\pard '
      + Rtf(T('MiniMax H3 (vidéo) n''est dans aucun choix : sa licence exclut plusieurs pays, dont l''Union européenne. Tu pourras l''ajouter ensuite, après avoir lu son avertissement.',
        'MiniMax H3 (video) is in none of these choices: its licence excludes several countries, including the European Union. You can add it later, after reading its warning.')));
  end;
  if (CurPageID = wpFinished) and (Choix.SelectedValueIndex = 4) then
    WizardForm.FinishedLabel.Caption := T('Il s''ouvre dans sa propre fenêtre.', 'It opens in its own window.') + #13#10#13#10
      + T('Tu y choisiras tes modèles, dès la première page.', 'You will choose your models there, on the first page.');
  // Un échec de WSL ou de Docker ne se voyait nulle part : l'assistant annonçait « prêt » et l'agent ne pouvait rien faire (2027-01-01).
  if (CurPageID = wpFinished) and OutilsRates then
    WizardForm.FinishedLabel.Caption := T('Il s''ouvre dans sa propre fenêtre.', 'It opens in its own window.') + #13#10#13#10
      + T('Il manque encore Docker, dont l''agent a besoin : dans Hermes OS, Garde, Services, « État de l''installation », clique sur Installer.',
        'Docker is still missing, and the agent needs it: in Hermes OS, Guard, Services, "Install status", click Install.');
  // « Prêt » serait faux après une étape ratée.
  if (CurPageID = wpFinished) and Rate then begin
    WizardForm.FinishedHeadingLabel.Caption := T('Une étape a échoué', 'A step failed');
    WizardForm.FinishedLabel.Caption := T('Menu Démarrer, Hermes OS, « Réparer » reprend là où l''installation s''est arrêtée.',
      'Start menu, Hermes OS, "Repair" picks up where the installation stopped.');
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Libre: Integer;
begin
  Result := True;
  if WizardSilent or (CurPageID <> Disque.ID) then
    exit;
  Libre := LibreSur(DossierChoisi);
  if (Libre < 0) or (Copy(DossierChoisi, 1, 2) = '\\') then begin
    MsgBox(T('Ce disque ne se lit pas. Choisis un disque de ce PC.', 'This drive cannot be read. Pick a drive of this PC.'), mbError, MB_OK);
    Result := False;
  end else if Libre < Poids(Choix.SelectedValueIndex) + 5 then begin
    MsgBox(T('Il reste ', 'Only ') + IntToStr(Libre) + T(' Go sur ce disque, il en faut ', ' GB left on this drive, ')
      + IntToStr(Poids(Choix.SelectedValueIndex) + 5) + T('.', ' GB needed.'), mbError, MB_OK);
    Result := False;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := Choix.CheckListBox.ItemCaption[Choix.SelectedValueIndex] + NewLine + NewLine + T('Programme : ', 'Program: ') + ExpandConstant('{app}');
  if (Disque.Values[0] <> '') and (Choix.SelectedValueIndex < 4) then
    Result := Result + NewLine + T('Modèles : ', 'Models: ') + DossierChoisi;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // Une mise à jour silencieuse ne doit pas s'arrêter sur un bouton « Suivant » grisé.
  Result := WizardSilent
    // Un seul disque : rien à demander. Déjà installé : les modèles restent où ils sont.
    or ((PageID = Disque.ID) and ((GetArrayLength(Disques) < 2) or (Choix.SelectedValueIndex = 4) or DejaInstalle));
end;

// Hermes Agent se pose en cinq à dix minutes sans changer d'étape : barre immobile, un débutant ferme la fenêtre (vu le 2027-01-01). Elle avance
// donc avec le temps, de moins en moins vite, sans atteindre l'étape suivante ; le temps écoulé montre que rien n'est figé.
function SetTimer(Fenetre, Numero, Millisecondes: Longword; Rappel: Longword): Longword;
  external 'SetTimer@user32.dll stdcall setuponly';
function KillTimer(Fenetre, Numero: Longword): Boolean;
  external 'KillTimer@user32.dll stdcall setuponly';

var
  EnCours, Prevu, Ecoule, Total: Integer;

procedure Battre(Fenetre, Message, Numero, Heure: Longword);
begin
  Ecoule := Ecoule + 1;
  Total := Total + 1;
  if (EnCours > 0) and (Braise <> nil) then
    Braise.Width := Round(Piste.Width * (10 + 15 * EnCours + 14.0 * Ecoule / (Ecoule + Prevu)) / 100);
  WizardForm.FilenameLabel.Caption := Format(T('En cours depuis %d min %.2d s', 'Running for %d min %.2d s'), [Total div 60, Total mod 60]);
end;

// Des repères sans accent (`installer/paquet.py`) : l'encodage des lignes reçues ici n'est pas documenté.
procedure Suivre(const S: String; const Error, FirstLine: Boolean);
var
  Etape: Integer;
begin
  if Copy(S, 1, 8) <> '##ETAPE ' then
    exit;
  Etape := StrToIntDef(Copy(S, 9, 1), 0);
  Avancer(10 + 15 * Etape);
  EnCours := Etape;
  Ecoule := 0;
  Prevu := 60;
  if Etape = 2 then
    Prevu := 240;
  case Etape of
    1: WizardForm.StatusLabel.Caption := T('Étape 1 sur 5 : Python et ses dépendances, environ 3 minutes',
      'Step 1 of 5: Python and its libraries, about 3 minutes');
    2: WizardForm.StatusLabel.Caption := T('Étape 2 sur 5 : Hermes Agent, 5 à 10 minutes',
      'Step 2 of 5: Hermes Agent, 5 to 10 minutes');
    3: WizardForm.StatusLabel.Caption := T('Étape 3 sur 5 : le moteur des modèles pour ta carte, environ 2 minutes',
      'Step 3 of 5: the model engine for your card, about 2 minutes');
    4: WizardForm.StatusLabel.Caption := T('Étape 4 sur 5 : services et réglages, environ une minute',
      'Step 4 of 5: services and settings, about a minute');
    5: WizardForm.StatusLabel.Caption := T('Étape 5 sur 5 : premier démarrage du cockpit, jusqu''à quelques minutes',
      'Step 5 of 5: first start of the cockpit, up to a few minutes');
  end;
end;

function Lot: String;
begin
  Result := '';
  if DepuisLeTerminal then
    Result := ' --lot ' + ExpandConstant('{param:formule|base}');
  if WizardSilent then
    exit;
  case Choix.SelectedValueIndex of
    0: Result := ' --lot base';
    1: Result := ' --lot essentiel';
    2: Result := ' --lot complet';
    3: Result := ' --lot studio';
  end;
  if (Disque.Values[0] <> '') and (Choix.SelectedValueIndex < 4) and (CompareText(DossierChoisi, DossierParDefaut) <> 0) then
    Result := Result + ' --modeles "' + DossierChoisi + '"';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Horloge: Longword;
  Journal, Options: String;
begin
  if CurStep <> ssPostInstall then
    exit;
  Journal := ExpandConstant('{app}\installation.log');
  WizardForm.FilenameLabel.Caption := '';
  // Sa fenêtre cachait la page qui demande de redémarrer.
  Options := ExpandConstant('{param:options|}');
  if Redemarrer then
    Options := Options + ' --sans-ouvrir';
  Horloge := SetTimer(0, 0, 1000, CreateCallback(@Battre));
  if not ExecAndLogOutput(ExpandConstant('{app}\outils\python\python.exe'), '-X utf8 -u -m installer.paquet --langue ' + ActiveLanguage + ' ' + Options + Lot,
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code, @Suivre) then
    Code := -1;
  KillTimer(0, Horloge);
  WizardForm.FilenameLabel.Caption := '';
  Rate := Code <> 0;
  if not Rate then
    Avancer(100)
  else
    SuppressibleMsgBox(T('L''installation n''est pas allée au bout.', 'The installation did not finish.') + #13#10#13#10
      + T('Le détail est dans :', 'Details are in:') + #13#10 + Journal + #13#10#13#10
      + T('Menu Démarrer, Hermes OS, « Réparer » reprend là où elle s''est arrêtée.', 'Start menu, Hermes OS, "Repair" picks up where it stopped.'), mbError, MB_OK, IDOK);
end;

// La valeur d'une ligne `CLE=valeur`.
function Reglage(Fichier, Cle: String): String;
var
  Lignes: TArrayOfString;
  I: Integer;
begin
  Result := '';
  if LoadStringsFromFile(Fichier, Lignes) then
    for I := 0 to GetArrayLength(Lignes) - 1 do
      if Pos(Cle + '=', Lignes[I]) = 1 then
        Result := Copy(Lignes[I], Length(Cle) + 2, Length(Lignes[I]));
end;

// Garder est la réponse par défaut, et la seule d'une désinstallation silencieuse. Effacer se confirme deux fois.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Donnees, Strata, Agent, Liste: String;
begin
  Donnees := ExpandConstant('{localappdata}\HermesOS');
  Strata := ExpandConstant('{%USERPROFILE}\.local\share\hermes-os-strata');
  Agent := ExpandConstant('{%USERPROFILE}\.hermes');
  if (CurUninstallStep <> usPostUninstall) or UninstallSilent then
    exit;
  DossierModeles := Reglage(Donnees + '\config\emplacement.env', 'HERMES_DOSSIER_MODELES');
  if CompareText(ExtractFileName(DossierModeles), NOM_MODELES) <> 0 then
    DossierModeles := '';
  // Posé par `installer/paquet.py`, seulement si ce dossier n'existait pas avant nous.
  AgentANous := FileExists(Donnees + '\agent-a-nous.txt') and DirExists(Agent);
  if SuppressibleMsgBox(T('Garder tes conversations, ta mémoire et tes modèles ?', 'Keep your conversations, memory and models?') + #13#10#13#10
    + T('Oui : une nouvelle installation les retrouvera.', 'Yes: a new installation will find them.') + #13#10
    + T('Non : ils seront effacés de ce PC.', 'No: they will be deleted from this PC.'), mbConfirmation, MB_YESNO, IDYES) = IDYES then
    exit;
  Liste := Donnees + #13#10 + Strata;
  if DossierModeles <> '' then
    Liste := Liste + #13#10 + DossierModeles;
  if SuppressibleMsgBox(T('Effacer définitivement ces dossiers ? Rien ne permettra de les retrouver.', 'Permanently delete these folders? Nothing will bring them back.') + #13#10#13#10
    + Liste + #13#10#13#10 + T('Docker, Obsidian et ton coffre restent.', 'Docker, Obsidian and your vault stay.'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) <> IDYES then
    exit;
  DelTree(Donnees, True, True, True);
  DelTree(Strata, True, True, True);
  if DossierModeles <> '' then
    DelTree(DossierModeles, True, True, True);
  if AgentANous and (SuppressibleMsgBox(T('Retirer aussi Hermes Agent ? Ses conversations, ses compétences et ses réglages seront effacés.',
    'Remove Hermes Agent too? Its conversations, skills and settings will be deleted.') + #13#10#13#10 + Agent, mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES) then
    DelTree(Agent, True, True, True);
end;
