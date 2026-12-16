; Script de Inno Setup para el instalador de GrabaDeck.
; Compilar con build_installer.bat (o abrir este archivo en Inno Setup y pulsar Compile).

#define MyAppName "GrabaDeck"
#define MyAppVersion "0.5.3"
#define MyAppPublisher "GrabaDeck"
#define MyAppExeName "GrabaDeck.exe"

[Setup]
AppId={{8C1F4E2A-6B7D-4E59-9C3A-2F5D7B9E1A04}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=instalador
OutputBaseFilename=GrabaDeck-Setup-{#MyAppVersion}
SetupIconFile=grabadeck\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\GrabaDeck\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; AppUserModelID = el mismo que usa el programa (main.py): asi la barra de tareas muestra el logo
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; AppUserModelID: "GrabaDeck.App"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; AppUserModelID: "GrabaDeck.App"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

; Nota: la biblioteca del usuario (listas y HOT CUEs) vive en %APPDATA%\GrabaDeck y NO se borra
; al desinstalar ni al instalar una versión nueva.
