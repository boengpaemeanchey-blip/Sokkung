; Inno Setup Script for ONC Caption Studio

#define MyAppName "ONC Caption Studio"
#define MyAppVersion "1.0.10"
#define MyAppPublisher "Sokkong-សុខគង់"
#define MyAppExeName "ONC_Caption_Studio.exe"

[Setup]
AppId={{8F4C92B4-1E7D-4C2A-9D5E-7A3B1F209801}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} (ជំនាន់ទី{#MyAppVersion} by {#MyAppPublisher})
AppPublisher={#MyAppPublisher}
VersionInfoVersion=1.0.10.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ONC Caption Studio - ជំនាន់ទី1.0.10 by Sokkong-សុខគង់
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=dist
OutputBaseFilename=ONC_Caption_Studio_Setup
SetupIconFile=assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\ONC_Caption_Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
