; Instalador de Vantia Monitoreo (Inno Setup 6).
; No se compila a mano: lo llama packaging/construir.py con /DAppVersion, /DDistDir,
; /DOutputDir e /DIconFile.
;
; Se instala por usuario (sin pedir permisos de administrador) en
; %LOCALAPPDATA%\Programs\Vantia Monitoreo. Los datos del usuario NO están aquí:
; %APPDATA%\Vantia (configuración y sesiones) y Documentos\Vantia\Extracciones.
; Por eso actualizar o desinstalar nunca los borra.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#ifndef AppName
  #define AppName "Vantia Monitoreo"
#endif
; GUID de la app SIN llaves (cada edición tiene el suyo; el de Monitoreo no cambia nunca: así se actualiza encima).
#ifndef AppGuid
  #define AppGuid "8C3F5E2A-6B1D-4C7E-9A42-5D7E1F0B9C31"
#endif
#ifndef AppMutexName
  #define AppMutexName "VantiaMonitoreoUnicaInstancia"
#endif
#ifndef ArchivoBase
  #define ArchivoBase "Vantia-Monitoreo"
#endif
#define AppExe AppName + ".exe"

[Setup]
; AppId fijo: identifica la app entre versiones (no cambiar nunca).
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Vantia
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#ArchivoBase}-{#AppVersion}-Setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
; Si la app está abierta, el instalador pide cerrarla (mismo nombre que en vantia_app.py).
AppMutex={#AppMutexName}
CloseApplications=yes
MinVersion=10.0

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Una versión nueva reemplaza por completo el programa (nunca los datos del usuario).
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licencias"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} (en el navegador)"; Filename: "{app}\{#AppExe}"; Parameters: "--navegador"
Name: "{group}\Licencias de terceros"; Filename: "{app}\licencias\AVISOS_DE_TERCEROS.txt"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
