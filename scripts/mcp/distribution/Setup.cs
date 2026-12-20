using System;using System.IO;using System.IO.Compression;using System.Reflection;using System.Security.Cryptography;using System.Collections.Generic;using System.Web.Script.Serialization;using System.Diagnostics;using System.Windows.Forms;
using System.Drawing;
[assembly:System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
class GenesisMcpSetup {
 static string Hex(byte[] bytes){return BitConverter.ToString(bytes).Replace("-","").ToLowerInvariant();}
 static string Hash(string file){using(var input=File.OpenRead(file))using(var hash=SHA256.Create())return Hex(hash.ComputeHash(input));}
 static void Unlinked(string file){for(var at=Path.GetFullPath(file);!String.IsNullOrEmpty(at);at=Path.GetDirectoryName(at))if((File.Exists(at)||Directory.Exists(at))&&(File.GetAttributes(at)&FileAttributes.ReparsePoint)!=0)throw new Exception("연결된 설치 경로는 사용할 수 없습니다.");}
 static string InstallPath(string value) {
  var directory=Path.GetFullPath(value.Trim()).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
  if(!Path.IsPathRooted(value.Trim())||directory.Length<=Path.GetPathRoot(Path.GetFullPath(value.Trim())).Length)throw new Exception("드라이브 안의 설치 폴더를 지정하세요.");
  Unlinked(directory);
  if(File.Exists(directory))throw new Exception("설치 위치에 파일이 있습니다. 다른 폴더를 선택하세요.");
  if(Directory.Exists(directory)&&Directory.GetFileSystemEntries(directory).Length!=0){
   var identity=Path.Combine(directory,"app","resources","update-release.json");
   if(!File.Exists(identity))throw new Exception("비어 있는 폴더를 선택하세요.");
   var release=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(identity));
   if(!release.ContainsKey("repository")||(string)release["repository"]!="pronisskor/Genesis_MCP")throw new Exception("다른 프로그램이 있는 폴더입니다. 새 폴더를 선택하세요.");
  }
  return directory;
 }
 static void Launch(string directory) {
  Process.Start(new ProcessStartInfo(Path.Combine(directory,"app","Genesis.exe")){WorkingDirectory=directory,UseShellExecute=true});
 }
 static void ApplyUpgrade(string destination,string stage,string archive,string sha256,Version version) {
  var shell=Path.Combine(Environment.SystemDirectory,"WindowsPowerShell","v1.0","powershell.exe");
  var script=Path.Combine(stage,"app","resources","setup","setup-upgrade.ps1");
  var arguments="-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \""+script+
   "\" -InstallRoot \""+destination+"\" -Archive \""+archive+"\" -ArchiveSHA256 "+sha256+" -Version "+version;
  using(var worker=Process.Start(new ProcessStartInfo(shell,arguments){WorkingDirectory=stage,UseShellExecute=false,CreateNoWindow=true})){
   worker.WaitForExit();
   if(worker.ExitCode==0)return;
  }
  var errorFile=Path.Combine(stage,"upgrade-error.txt");
  var code=File.Exists(errorFile)?File.ReadAllText(errorFile).Trim():"";
  if(code=="INSTALL_APP_RUNNING")throw new Exception("Genesis와 연결된 MCP 프로그램을 종료한 뒤 설치를 다시 실행하세요.");
  if(code=="INSTALL_UPDATE_PENDING")throw new Exception("이전 업데이트 작업을 마칠 때까지 기다린 뒤 다시 설치하세요.");
  throw new Exception("업데이트를 적용하지 못했습니다. 기존 설치 상태를 확인하세요.");
 }
 static string ChooseInstallPath(string initial) {
  Application.EnableVisualStyles();
  using(var form=new Form{Text="Genesis MCP 설치",ClientSize=new Size(590,237),FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,MinimizeBox=false,StartPosition=FormStartPosition.CenterScreen,AutoScaleMode=AutoScaleMode.Font}){
   var title=new Label{Text="Genesis MCP 설치",Left=28,Top=25,Width=535,Height=33,Font=new Font(SystemFonts.MessageBoxFont.FontFamily,16,FontStyle.Bold)};
   var detail=new Label{Text="Genesis MCP 프로그램을 설치합니다.\n필요한 실행환경과 모델은 설치 후 앱에서 선택할 수 있습니다.",Left=29,Top=69,Width=532,Height=48};
   var location=new TextBox{Text=initial,Left=28,Top=122,Width=439,Visible=false,AccessibleName="설치 폴더"};
   var browse=new Button{Text="찾아보기…",Left=477,Top=119,Width=85,Height=28,Visible=false};
   var back=new Button{Text="이전",Left=281,Top=184,Width=85,Height=30,Enabled=false};
   var next=new Button{Text="다음",Left=375,Top=184,Width=90,Height=30};
   var cancel=new Button{Text="취소",Left=472,Top=184,Width=90,Height=30,DialogResult=DialogResult.Cancel};
   form.Controls.AddRange(new Control[]{title,detail,location,browse,back,next,cancel});form.AcceptButton=next;form.CancelButton=cancel;
   bool selecting=false;
   Action<bool> show=active=>{selecting=active;title.Text=active?"설치 위치 선택":"Genesis MCP 설치";detail.Text=active?"프로그램을 설치할 드라이브와 폴더를 선택하세요.":"Genesis MCP 프로그램을 설치합니다.\n필요한 실행환경과 모델은 설치 후 앱에서 선택할 수 있습니다.";location.Visible=browse.Visible=back.Enabled=active;next.Text=active?"설치":"다음";if(active)location.Focus();};
   back.Click+=(sender,eventArgs)=>show(false);
   browse.Click+=(sender,eventArgs)=>{using(var dialog=new FolderBrowserDialog{Description="Genesis MCP를 설치할 폴더를 선택하세요.",ShowNewFolderButton=true}){if(Directory.Exists(location.Text))dialog.SelectedPath=location.Text;if(dialog.ShowDialog(form)==DialogResult.OK){var chosen=dialog.SelectedPath;location.Text=Directory.GetFileSystemEntries(chosen).Length==0||File.Exists(Path.Combine(chosen,"app","Genesis.exe"))?chosen:Path.Combine(chosen,"GenesisMCP");}}};
   next.Click+=(sender,eventArgs)=>{if(!selecting){show(true);return;}try{location.Text=InstallPath(location.Text);form.DialogResult=DialogResult.OK;}catch(Exception error){MessageBox.Show(form,error.Message,"설치 위치 확인",MessageBoxButtons.OK,MessageBoxIcon.Warning);}};
   return form.ShowDialog()==DialogResult.OK?location.Text:null;
  }
 }
 [STAThread] static int Main(string[] args){AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);bool quiet=false,extractOnly=false;string destination=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","GenesisMCP");string stage=null;
  try{for(int i=0;i<args.Length;i++){if(args[i]=="--quiet")quiet=true;else if(args[i]=="--extract-only")extractOnly=true;else if(args[i]=="--install-root"&&i+1<args.Length)destination=Path.GetFullPath(args[++i]);else throw new Exception("설치 옵션을 확인하세요.");}
   if(!quiet&&!extractOnly){destination=ChooseInstallPath(destination);if(destination==null)return 0;}
   destination=InstallPath(destination);var serializer=new JavaScriptSerializer{MaxJsonLength=16*1024*1024};
   var installedIdentity=Path.Combine(destination,"app","resources","update-release.json");
   var installed=File.Exists(installedIdentity)?serializer.Deserialize<Dictionary<string,object>>(File.ReadAllText(installedIdentity)):null;
   var parent=Path.GetDirectoryName(destination);Directory.CreateDirectory(parent);Unlinked(parent);stage=Path.Combine(parent,".genesis-mcp-install-"+Guid.NewGuid().ToString("N").Substring(0,8));Directory.CreateDirectory(stage);
   var package=Path.Combine(stage,"payload.zip");using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("program.zip"))using(var output=File.Create(package))input.CopyTo(output);
   string expected;using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("program.sha256"))using(var reader=new StreamReader(input))expected=reader.ReadToEnd().Trim();if(Hash(package)!=expected)throw new Exception("설치 파일 검증에 실패했습니다.");
   long expanded=0;var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);using(var archive=ZipFile.OpenRead(package)){if(archive.Entries.Count>30000)throw new Exception("설치 파일 수 제한 초과");foreach(var entry in archive.Entries){var name=entry.FullName;if(name.EndsWith("/"))continue;if(name.Length>220||name.IndexOfAny(new[]{'\\',':','\0','<','>','\"','|','?','*'})>=0||name.StartsWith("/")||!seen.Add(name)||((entry.ExternalAttributes>>16)&61440)==40960)throw new Exception("잘못된 설치 파일 경로입니다.");foreach(var part in name.Split('/'))if(part==""||part=="."||part==".."||part.EndsWith(" ")||part.EndsWith(".")||System.Text.RegularExpressions.Regex.IsMatch(part,@"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)",System.Text.RegularExpressions.RegexOptions.IgnoreCase))throw new Exception("설치 경로 제한");expanded+=entry.Length;if(expanded>2147483648)throw new Exception("설치 크기 제한 초과");var file=Path.GetFullPath(Path.Combine(stage,name));if(!file.StartsWith(stage+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new Exception("설치 경로 이탈");Directory.CreateDirectory(Path.GetDirectoryName(file));using(var input=entry.Open())using(var output=new FileStream(file,FileMode.CreateNew))input.CopyTo(output);}}
   var manifest=serializer.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(stage,"PROGRAM.json")));if((string)manifest["product"]!="com.genesis.mcp")throw new Exception("설치 제품 정보 불일치");var files=(Dictionary<string,object>)manifest["files"];if(seen.Count!=files.Count+1)throw new Exception("설치 파일 목록 불일치");foreach(var item in files)if(Hash(Path.Combine(stage,item.Key))!=(string)item.Value)throw new Exception("설치 파일 해시 불일치");
   if(installed!=null){
    var installedVersion=new Version((string)installed["version"]);
    var incomingVersion=new Version((string)manifest["version"]);
    if(incomingVersion>installedVersion)ApplyUpgrade(destination,stage,package,expected,incomingVersion);
    if(!extractOnly)Launch(destination);
    return 0;
   }
   File.Delete(package);
   File.WriteAllText(Path.Combine(stage,"mcp-installation.json"),"{\"schema_version\":1,\"data_root\":\"data\"}");
   Unlinked(destination);if(Directory.Exists(destination))Directory.Delete(destination,false);Directory.Move(stage,destination);stage=null;
   if(!extractOnly)Launch(destination);return 0;
  }catch(Exception error){if(!quiet)MessageBox.Show(error.Message,"Genesis MCP 설치");else Console.Error.WriteLine(error.GetType().Name+": "+error.Message);return 1;}finally{if(stage!=null&&Directory.Exists(stage)){Unlinked(stage);var parent=Path.GetDirectoryName(destination);if(Path.GetFullPath(stage).StartsWith(Path.GetFullPath(parent)+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)&&Path.GetFileName(stage).StartsWith(".genesis-mcp-install-"))Directory.Delete(stage,true);}}
 }
}
