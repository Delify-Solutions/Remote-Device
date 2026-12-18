; Bo cai iPhone Farm cho Windows (Inno Setup 6). Dung boi packaging/build.sh:
;   ISCC /DIpfVer=<ban> /DIpfStage=<thu muc da gom> /DIpfOutDir=<thu muc ra> /DIpfOutName=<ten tep> installer.iss
; (ten bien co tien to Ipf: "Ver" la bien co san cua bo tien xu ly Inno Setup, dat de len la hong)
; Cai vao %LOCALAPPDATA%\iPhoneFarm (khong can quyen admin; app ghi du lieu vao app\data ngay trong thu muc cai).
; Chu trong tep nay viet khong dau de khong phu thuoc bang ma cua may dung.

#ifndef IpfVer
  #define IpfVer "dev"
#endif
#ifndef IpfStage
  #define IpfStage "..\..\build\stage"
#endif
#ifndef IpfOutDir
  #define IpfOutDir "..\..\dist"
#endif
#ifndef IpfOutName
  #define IpfOutName "iPhoneFarm-Setup"
#endif

[Setup]
AppId={{6C0E5F0B-5D3A-4E0B-9C55-1F7B1E6F2A41}
AppName=iPhone Farm
AppVersion={#IpfVer}
AppPublisher=Delify Solutions
DefaultDirName={localappdata}\iPhoneFarm
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#IpfOutDir}
OutputBaseFilename={#IpfOutName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=iPhone Farm {#IpfVer}
CloseApplications=yes
SetupLogging=yes
; bo cai them {app}\bin (chi chua lenh "farm") vao PATH cua nguoi dung -> bao cho Windows biet bien moi truong da doi.
; KHONG them ca thu muc cai: trong do con setup.bat / run.bat / install-env.bat - ten qua chung, go nham o cua so lenh la chay.
ChangesEnvironment=yes

#ifdef IpfDrivers
[Tasks]
Name: "drivers"; Description: "Cai driver cho board ESP32 - CP210x / CH340 (Windows hoi quyen quan tri mot lan)"; GroupDescription: "Driver:"
#endif

[InstallDelete]
; Khong xoa app\data. Thay cau hinh sau khi cai thanh cong.
Type: files; Name: "{app}\app\defaults\settings.json"
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\wheels"
Type: filesandordirs; Name: "{app}\models"
; (thu muc {app}\drivers KHONG bi xoa khi cai de: nguoi dung co the da tu giai nen driver cua hang vao do)

[Files]
Source: "{#IpfStage}\app\install_defaults.py"; Flags: dontcopy
Source: "{#IpfStage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\iPhone Farm"; Filename: "{app}\run.bat"; WorkingDir: "{app}"; Comment: "iPhone Farm Manager"
Name: "{autodesktop}\iPhone Farm"; Filename: "{app}\run.bat"; WorkingDir: "{app}"; Comment: "iPhone Farm Manager"

[Run]
Filename: "{app}\run.bat"; WorkingDir: "{app}"; Description: "Mo iPhone Farm"; Flags: postinstall nowait skipifsilent shellexec; Check: EnvOk

[UninstallDelete]
; .venv tao luc cai (khong nam trong danh sach tep cua bo cai). app\data (du lieu nguoi dung) duoc giu lai.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\wheels"
Type: filesandordirs; Name: "{app}\drivers"
Type: files; Name: "{app}\install.log"

[Code]
var
  EnvFailed: Boolean;

{ PATH cua NGUOI DUNG (HKCU\Environment) - khong can quyen quan tri. Chi them khi chua co; go dung muc cua minh khi go cai. }
function PathWithout(P, Dir: string): string;
var
  Item: string;
  I: Integer;
begin
  Result := '';
  P := P + ';';
  while P <> '' do
  begin
    I := Pos(';', P);
    Item := Copy(P, 1, I - 1);
    Delete(P, 1, I);
    if (Item <> '') and (CompareText(RemoveBackslashUnlessRoot(Item), RemoveBackslashUnlessRoot(Dir)) <> 0) then
    begin
      if Result <> '' then Result := Result + ';';
      Result := Result + Item;
    end;
  end;
end;

procedure AddToUserPath(Dir: string);
var
  P: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', P) then P := '';
  P := PathWithout(P, Dir);
  if P <> '' then P := P + ';';
  RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', P + Dir);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  P: string;
begin
  if (CurUninstallStep = usPostUninstall) and RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', P) then
    RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', PathWithout(P, ExpandConstant('{app}\bin')));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  rc: Integer;
  py: String;
begin
  Result := '';
  if not DirExists(ExpandConstant('{app}\app\data')) then exit;
  ExtractTemporaryFile('install_defaults.py');
  py := ExpandConstant('{app}\runtime\python.exe');
  if not Exec(py, '-I "' + ExpandConstant('{tmp}\install_defaults.py') + '" --check "' + ExpandConstant('{app}\app') + '"', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, rc) or (rc <> 0) then
    Result := 'Dong iPhone Farm va kiem tra don dang do truoc khi cai lai.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  rc: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    AddToUserPath(ExpandConstant('{app}\bin'));
#ifdef IpfDrivers
    if WizardIsTaskSelected('drivers') then
    begin
      WizardForm.StatusLabel.Caption := 'Dang cai driver board ESP32 (Windows se hoi quyen quan tri)...';
      rc := -1;
      { pnputil can quyen quan tri: chay qua "runas". Tu choi / loi thi KHONG lam hong viec cai app - vao app > Cai dat > He thong bam "Cai driver" sau. }
      if ShellExec('runas', ExpandConstant('{sysnative}\pnputil.exe'), '/add-driver "' + ExpandConstant('{app}\drivers\*.inf') + '" /subdirs /install',
                   '', SW_HIDE, ewWaitUntilTerminated, rc) then
        Log('pnputil /add-driver: ma ' + IntToStr(rc))
      else
        Log('khong cai duoc driver board (tu choi quyen quan tri?), ma ' + IntToStr(rc));
    end;
#endif
    WizardForm.StatusLabel.Caption := 'Dang cai moi truong Python va thu vien (1-3 phut, khong can mang)...';
    WizardForm.FilenameLabel.Caption := '';
    rc := -1;
    if (not Exec(ExpandConstant('{cmd}'), '/c ""' + ExpandConstant('{app}\install-env.bat') + '""', ExpandConstant('{app}'),
                 SW_HIDE, ewWaitUntilTerminated, rc)) or (rc <> 0) or (not FileExists(ExpandConstant('{app}\.venv\ipf-ok')))
       or (not Exec(ExpandConstant('{app}\.venv\Scripts\python.exe'), '-I app\install_defaults.py --apply', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, rc)) or (rc <> 0) then
    begin
      EnvFailed := True;
      Log('install-env.bat that bai, ma ' + IntToStr(rc));
      { SuppressibleMsgBox: khi cai im lang (/SUPPRESSMSGBOXES) khong hien hop thoai, khong treo }
      SuppressibleMsgBox('Cai moi truong Python KHONG thanh cong - app chua chay duoc.' + #13#10 + #13#10 +
             'Xem chi tiet trong tep:' + #13#10 + ExpandConstant('{app}\install.log'), mbError, MB_OK, IDOK);
    end;
  end;
end;

function EnvOk: Boolean;
begin
  Result := not EnvFailed;
end;

function GetCustomSetupExitCode: Integer;
begin
  if EnvFailed then
    Result := 3
  else
    Result := 0;
end;
