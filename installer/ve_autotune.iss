[Setup]
AppName=VE Autotune
AppVersion=0.1.0
DefaultDirName={autopf}\VE Autotune
DefaultGroupName=VE Autotune
OutputDir=..\installer_out
OutputBaseFilename=ve_autotune_setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Files]
Source: "..\dist\ve_autotune_gui\*"; DestDir: "{app}\gui"; Flags: recursesubdirs ignoreversion
Source: "..\dist\ve_autotune\*"; DestDir: "{app}\cli"; Flags: recursesubdirs ignoreversion
Source: "vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\VE Autotune"; Filename: "{app}\gui\ve_autotune_gui.exe"
Name: "{autodesktop}\VE Autotune"; Filename: "{app}\gui\ve_autotune_gui.exe"

[Run]
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Instalacja Visual C++ Runtime..."; Flags: waituntilterminated
Filename: "{app}\gui\ve_autotune_gui.exe"; Description: "Uruchom VE Autotune"; Flags: nowait postinstall skipifsilent
