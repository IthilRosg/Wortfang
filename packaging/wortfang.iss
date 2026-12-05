; Inno Setup 6 script. Build:  uv run python tools/build.py --installer
; (or: iscc /DAppVersion=0.2.0 /DSourceDir=dist\Wortfang /DOutputDir=dist packaging\wortfang.iss)
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\Wortfang"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{6B0B8E54-3D1C-4C0B-9C0E-5E0F1F7A7A11}
AppName=Wortfang
AppVersion={#AppVersion}
AppPublisher=Wortfang
AppPublisherURL=https://github.com/IthilRosg/Wortfang
AppSupportURL=https://github.com/IthilRosg/Wortfang/issues
; No administrator rights: everything goes into the user's profile.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Wortfang
DefaultGroupName=Wortfang
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Wortfang-{#AppVersion}-setup
SetupIconFile=wortfang.ico
UninstallDisplayIcon={app}\Wortfang.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; an update installs over the old folder: drop the old libraries first so renamed or removed files do not pile up
; (user data lives in %LOCALAPPDATA%\Wortfang, never in here)
; Only when the folder really is a Wortfang installation: a user who picked another folder keeps its contents.
Type: filesandordirs; Name: "{app}\_internal"; Check: IsWortfangInstallation

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Wortfang"; Filename: "{app}\Wortfang.exe"
Name: "{autodesktop}\Wortfang"; Filename: "{app}\Wortfang.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Wortfang.exe"; Description: "{cm:LaunchProgram,Wortfang}"; Flags: nowait postinstall skipifsilent

[CustomMessages]
russian.KeepData=Удалить и ваш словарь с настройками (папка %LOCALAPPDATA%\Wortfang)?%n%nЕсли нажать «Нет», слова сохранятся: после повторной установки они снова будут на месте. Скачанная модель перевода (около 235 МБ) лежит там же и удалится вместе с папкой.
english.KeepData=Also delete your vocabulary and settings (the %LOCALAPPDATA%\Wortfang folder)?%n%nIf you choose No, your words are kept and will be there after a reinstall. The downloaded translation model (about 235 MB) lives in the same folder and is removed with it.

[Code]
function IsWortfangInstallation: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Wortfang.exe')) and FileExists(ExpandConstant('{app}\unins000.exe'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\Wortfang');
    { A silent uninstall never deletes the vocabulary. }
    if DirExists(DataDir) and (not UninstallSilent) then
      if MsgBox(ExpandConstant('{cm:KeepData}'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
