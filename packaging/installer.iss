; Instalador de Pdf2MD (Inno Setup 6). No necesita permisos de administrador.
#define AppName "PDF a Markdown"
#define AppVersion "0.1.0"

[Setup]
AppId={{6C7E1C55-4D1B-4E59-9F3C-2B7A4E1D9A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Pdf2MD
DefaultDirName={localappdata}\Programs\Pdf2MD
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\salida
OutputBaseFilename=Instalar-Pdf2MD
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\Pdf2MD.exe
LicenseFile=..\LICENSE

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un icono en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "..\dist\Pdf2MD\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Pdf2MD.exe"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\Pdf2MD.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Pdf2MD.exe"; Description: "Abrir {#AppName} ahora"; Flags: nowait postinstall skipifsilent
