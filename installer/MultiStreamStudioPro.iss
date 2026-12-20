; MultiStream Studio Pro - Windows installer (Inno Setup 6.7+)
; Built by build_exe.bat, which passes /DAppVersion=x.y.z from multistream/version.py.
;
; Upgrades: AppId below must NEVER change. A newer Setup (e.g. 4.0.0) finds the
; installed copy through it, installs into the same folder, replaces the old files
; and keeps the user's streams/settings (they live in %APPDATA%, not in {app}).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "MultiStream Studio Pro"
#define AppExe "MultiStreamStudioPro.exe"
#define BuildDir "build"

[Setup]
AppId={{C7371BC0-6E4E-4F74-89A7-247A9C20B426}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=MultiStream Studio
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup

DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
UsePreviousAppDir=yes
; Per-user install (no admin prompt), like most modern apps. /ALLUSERS on the command line installs for everyone.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

; Close a running copy so its files can be replaced during an upgrade.
CloseApplications=force
RestartApplications=no

OutputDir=..\release
OutputBaseFilename=MultiStreamStudioPro-Setup-{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes

; ---- Look: follows the app's own light/dark palette (utils.py) ----
WizardStyle=modern dynamic includetitlebar
WizardSizePercent=110,110
WizardBackColor=#F3F5F9
WizardBackColorDynamicDark=#0B0D12
WizardImageFile={#BuildDir}\wizard_light_100.bmp,{#BuildDir}\wizard_light_125.bmp,{#BuildDir}\wizard_light_150.bmp,{#BuildDir}\wizard_light_175.bmp,{#BuildDir}\wizard_light_200.bmp
WizardImageFileDynamicDark={#BuildDir}\wizard_dark_100.bmp,{#BuildDir}\wizard_dark_125.bmp,{#BuildDir}\wizard_dark_150.bmp,{#BuildDir}\wizard_dark_175.bmp,{#BuildDir}\wizard_dark_200.bmp
WizardSmallImageFile={#BuildDir}\small_light_100.bmp,{#BuildDir}\small_light_125.bmp,{#BuildDir}\small_light_150.bmp,{#BuildDir}\small_light_175.bmp,{#BuildDir}\small_light_200.bmp
WizardSmallImageFileDynamicDark={#BuildDir}\small_dark_100.bmp,{#BuildDir}\small_dark_125.bmp,{#BuildDir}\small_dark_150.bmp,{#BuildDir}\small_dark_175.bmp,{#BuildDir}\small_dark_200.bmp
WizardImageStretch=no
WizardImageBackColor=#F3F5F9
WizardImageBackColorDynamicDark=#0B0D12

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Remove the previous version's bundled libraries before copying the new ones,
; so no stale files from an older build are left behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#BuildDir}\app\MultiStreamStudioPro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
var
  InstalledVersion: String;

function GetInstalledVersion(): String;
var
  Key: String;
begin
  Result := '';
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C7371BC0-6E4E-4F74-89A7-247A9C20B426}_is1';
  if not RegQueryStringValue(HKCU, Key, 'DisplayVersion', Result) then
    if not RegQueryStringValue(HKLM64, Key, 'DisplayVersion', Result) then
      RegQueryStringValue(HKLM32, Key, 'DisplayVersion', Result);
end;

function InitializeSetup(): Boolean;
var
  OldPacked, NewPacked: Int64;
begin
  Result := True;
  InstalledVersion := GetInstalledVersion();
  if (InstalledVersion <> '') and StrToVersion(InstalledVersion, OldPacked)
     and StrToVersion('{#AppVersion}', NewPacked) then
  begin
    if ComparePackedVersion(OldPacked, NewPacked) > 0 then
    begin
      MsgBox('A newer version of {#AppName} (' + InstalledVersion + ') is already installed.' + #13#10 +
             'This setup (' + '{#AppVersion}' + ') will not replace it.', mbInformation, MB_OK);
      Result := False;
    end;
  end;
end;

procedure InitializeWizard();
begin
  if InstalledVersion <> '' then
  begin
    WizardForm.WelcomeLabel1.Caption := 'Update {#AppName}';
    if InstalledVersion = '{#AppVersion}' then
      WizardForm.WelcomeLabel2.Caption :=
        'Version {#AppVersion} is already installed. Setup will repair it by reinstalling the same version.' + #13#10#13#10 +
        'Your streams and settings are kept.' + #13#10#13#10 + 'Click Next to continue.'
    else
      WizardForm.WelcomeLabel2.Caption :=
        'Setup will update {#AppName} from version ' + InstalledVersion + ' to {#AppVersion}.' + #13#10#13#10 +
        'The old version is replaced in place. Your streams, stream keys and settings are kept.' + #13#10#13#10 +
        'If the app is open, Setup will close it. Click Next to continue.';
  end;
end;
