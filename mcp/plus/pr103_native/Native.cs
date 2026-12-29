using System.Reflection;
using System.IO;
using Ninject;
using CommandProcessor;
using System.Text;
using System.Windows.Threading;
using F=System.Windows.Forms.Application;
class Native {
 const string dir="C:/Program Files/Owen/Owen Logic";
 const BindingFlags flags=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
 static Assembly app;
 static Type T(string n)=>app.GetType("ProgramRelayFBD."+n,true);
 static object Call(object o,string n,params object[] a){
 var t=o as Type??o.GetType();
 return t.GetMethods(flags).First(x=>x.Name==n&&x.GetParameters().Length==a.Length).Invoke(o is Type?null:o,a);}
 static object Field(object o,string n)=>o.GetType().GetField(n,flags).GetValue(o);
 static void Log(object o)=>Console.Error.WriteLine(o);
 static bool Offline(ref Task __result){__result=Task.CompletedTask;return false;}
 static void Isolate(){
 var h=new HarmonyLib.Harmony("local.owen.offline");
 foreach(var pair in new[]{("InfrastructureLayer.Adapters.PollDeviceService","StartPollingDevices"),("InfrastructureLayer.Adapters.FormPresenter","CheckUpdates"),("InfrastructureLayer.Adapters.FormPresenter","TryLoadInformationMessage")}){
 var target=T(pair.Item1).GetMethod(pair.Item2,flags)??throw new MissingMethodException(pair.Item2);
 h.Patch(target,prefix:new HarmonyLib.HarmonyMethod(typeof(Native).GetMethod("Offline",flags)));
 }
 Log("offline");
 }
 [STAThread] static void Main(string[] args){
 Console.SetError(new StreamWriter(args[1]+".log"){AutoFlush=true});
 AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{
 foreach(var sub in new[]{"runtimes/win/lib/net6.0","runtimes/win/lib/netstandard2.0","","ST","InputOutputModules"}){
 var path=Path.Combine(dir,sub,new AssemblyName(e.Name).Name+".dll");
 if(File.Exists(path))return Assembly.LoadFrom(path);}
 return null;};
 AppDomain.CurrentDomain.SetData("APP_CONTEXT_BASE_DIRECTORY",dir+"/");
 Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
 Directory.SetCurrentDirectory(dir);
 app=Assembly.LoadFrom(dir+"/ProgramRelayFBD.dll");
 var version=app.GetName().Version.ToString();
 Log("owen_version "+version);
 if(version!="3.3.379.0" && version!="3.4.381.0"){
  Log("Unsupported Owen Logic "+version+". Supported: 3.3.379.0, 3.4.381.0.");
  Environment.Exit(5);
 }

 System.Net.Http.HttpClient.DefaultProxy=new System.Net.WebProxy("http://127.0.0.1:1");
 try{Isolate();}catch(Exception e){Log(e);Environment.Exit(4);}
 var timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(1)};
 timer.Tick+=async(s,e)=>{
 var form=T("Program").GetField("ptrForm",flags).GetValue(null);
 if(form==null){Log("initializing");return;}
 timer.Stop();
 try{await Run(args,form);Environment.Exit(0);}catch(Exception ex){Log(ex.GetBaseException());Environment.Exit(2);}
 };
 Dispatcher.CurrentDispatcher.BeginInvoke(new Action(()=>{Log("dispatcher");timer.Start();}));
 Log("start");
 try{Call(T("Program"),"Main",(object)new string[]{"/hide"});}catch(Exception ex){Log(ex);Environment.Exit(3);}
 }
 static async Task Run(string[] args,object form){
 Log("open");
 var output=Activator.CreateInstance(T("InfrastructureLayer.PipeErrorStreamOut"),(Action<string>)(s=>Log("Owen: "+s)));
 var open=(Task)Call(Field(form,"_serializationPresenter"),"OpenFileProjectAsync",args[0],output);
 await open;
 var doc=Call(open,"get_Result")??throw new Exception("No document");
 Log(doc);
 var view=Call(form,"GetActiveView");
 Log(view);
 var compiler=Call(doc,"CreateCompiler",view,true);
 Log(compiler);
 var presenter=Call(form,"get_Presenter");
 if(args[1].EndsWith("sim.json")){
 var req=System.Text.Json.JsonDocument.Parse(File.ReadAllText(args[2])).RootElement;
 await (Task)Call(presenter,"SwitchSimulationMode",form);
 var vars=(System.Collections.IDictionary)Field(Field(presenter,"_projectSimulationVariableRepo"),"_variableInfos");
 view=Call(form,"GetActiveView");
 var service=Call(Field(view,"_simulatorService"),"get_Value");
 Call(service,"set_ValueCycleMs",req.GetProperty("period_ms").GetUInt32());
 var names=new Dictionary<string,Owen.ProgrammableRelay.BaseVariable>();
 var dup=new HashSet<string>();
 foreach(System.Collections.DictionaryEntry pair in vars){
 var name=Call(pair.Value,"get_NameVariable").ToString();
 if(!names.TryAdd(name,(Owen.ProgrammableRelay.BaseVariable)pair.Key))dup.Add(name);
 names[Call(pair.Value,"get_UniqueId").ToString()]=(Owen.ProgrammableRelay.BaseVariable)pair.Key;
 }
 Log("variables "+vars.Count);
 var infos=(System.Collections.IEnumerable)Call(Call(doc,"get_ManagerInfoVariables"),"GetVariables",(object)null);
 var index=T("BaseVariableInfo").GetField("_indexVariable",flags);
 var active=Field(view,"_compiler");
 var evt=active.GetType().GetEvent("AfterRunningStep");
 Action<object,object> capture=(_,item)=>{
 var program=(Owen.ProgrammableRelay.ProgramCode)Call(item,"get_Program");
 foreach(var v in infos){
 int id=(int)index.GetValue(v);
 if(id<0)continue;
 var real=program.GetVariable(id);
 if(real==null)continue;
 var name=Call(v,"get_NameVariable").ToString();
 var uid=Call(v,"get_UniqueId").ToString();
 if(names.ContainsKey(uid))continue;
 if(!names.TryAdd(name,real))dup.Add(name);
 names[uid]=real;
 }
 };
 evt.AddEventHandler(active,Delegate.CreateDelegate(evt.EventHandlerType,capture.Target,capture.Method));
 var trace=new List<object>();
 foreach(var step in req.GetProperty("steps").EnumerateArray()){
 foreach(var change in step.EnumerateObject()){
 if(!System.Text.RegularExpressions.Regex.IsMatch(change.Name,@"^I[1-9][0-9]?$")||dup.Contains(change.Name))throw new Exception("Invalid input "+change.Name);
 var input=names[change.Name];
 input.SetSimulationValue(BitConverter.GetBytes(change.Value.GetBoolean()?1:0));
 }
 await (Task)Call(presenter,"RunOneSimulationStepOnly",view);
 var vals=new Dictionary<string,object>();
 foreach(var name in req.GetProperty("watch").EnumerateArray().Select(n=>n.GetString())){
 if(!names.ContainsKey(name)||dup.Contains(name)){Log("unavailable "+name);continue;}
 vals[name]=names[name].ValueSimulator;
 }
 trace.Add(new{ms=((TimeSpan)Call(service,"get_CurrentTime")).TotalMilliseconds,values=vals});
 }
 File.WriteAllText(args[1],System.Text.Json.JsonSerializer.Serialize(new{trace,variables=vars.Count,available=names.Keys.Where(n=>!Guid.TryParse(n,out _)&&!dup.Contains(n))}));
 return;
 }
 var env=Call(presenter,"CreateBuildEnvironment");
 object E(string n)=>Field(env,"_"+n);
 object New(string name,params object[] a)=>Activator.CreateInstance(T(name),flags,null,a,null);
 var dev=E("deviceDescriptionRepository");
 var ser=E("descriptionItemSerializer");
 var extra=E("additionalFileRecordRepository");
 var settings=E("projectSettingsModelRepo");
 var repo=New("InfrastructureLayer.Adapters.ContainersVer2.ContainerRepository",E("containerTemplateRepository"),New("InfrastructureLayer.ContainersVer2.DescriptionItemFileRepository",ser),dev,ser);
 var files=New("ApplicationLayer.ContainersVer2.BuildCompilerFilesService",E("generateContainerInstances"),extra,E("updateLinkNodesService"),dev,repo);
 var complete=New("ApplicationLayer.ContainersVer2.CompilationCompletedEventHandler",files,extra,New("InfrastructureLayer.WriteToFileService"),New("InfrastructureLayer.Adapters.ContainersVer2.Master.RemoteSlaveDeviceRepository",settings),compiler,E("networkVariableToParameterDataRepository"),dev,repo,E("variableUniqueIdModificatorRepository"));
 var find=E("findDescriptorSectionService");
 var crc=New("ApplicationLayer.ContainersVer2.Builder.ProgramCrcCalculatedEventHandler",repo,find,dev,presenter);
 Call(New("ApplicationLayer.ContainersVer2.UpdateAlgorithmParametersToLogicContainerService",repo,find,dev,settings),"Update");
 void Register(object handler,bool asyncHandler){
 var method=handler.GetType().GetMethod("Handle",flags);
 var type=method.GetParameters()[0].ParameterType;
 var bind=typeof(DomainTemplates.DomainEvents).GetMethods(flags).First(m=>m.Name==(asyncHandler?"RegisterAsyncHandler":"RegisterHandler")&&m.IsGenericMethod&&m.GetParameters().Length==1).MakeGenericMethod(type);
 bind.Invoke(null,new[]{method.CreateDelegate(bind.GetParameters()[0].ParameterType,handler)});
 }
 DomainTemplates.DomainEvents.RegisterHandler<Owen.ProgrammableRelay.Events.OutOfMemoryEvent>(ev=>throw new Exception(ev.Message));
 DomainTemplates.DomainEvents.RegisterHandler<ProgramRelayFBD.DomainLayer.Events.ElementNotCompatibleWithDeviceEvent>(ev=>throw new Exception(ev.Message));
 DomainTemplates.DomainEvents.RegisterHandler<ProgramRelayFBD.DomainLayer.Events.MemorySizeUsedChangedEvent>(ev=>Log("memory "+System.Text.Json.JsonSerializer.Serialize(new{ev.RamSizeUsed,ev.RomSizeUsed,ev.RetainSizeUsed,ev.StackSizeUsed,ev.FunctionalBlockCount,ev.VariableCount})));
  Register(complete,true);Register(crc,false);
 await (Task)Call(presenter,"RunCompilerWithCancellation",compiler,CancellationToken.None);
 Log("compiled");
 var runner=Field(presenter,"_runProgramBuilderFile");
 var family=Call(Call(doc,"get_DeviceDescription"),"get_DeviceFamily");
 Log(Call(T("OwenLogicFolderPath"),"get_OwenLogicOutputPath"));
 Log(Call(family,"get_ProgramBuilderFileName"));
 var build=(Task)Call(runner,"Run",family);
 await build;
 var bytes=(byte[])Call(Call(build,"get_Result"),"get_Data");
 var outdir=(string)Call(T("OwenLogicFolderPath"),"get_OwenLogicOutputPath");
 if(bytes.Length==0||!bytes.SequenceEqual(File.ReadAllBytes(Path.Combine(outdir,"default.prg"))))throw new Exception("Image mismatch");
 var logFile=Path.Combine(outdir,"..","Logic.log");
 if(File.Exists(logFile))File.Copy(logFile,args[1]+".builder.log");
 int seq=0;
 foreach(var record in (System.Collections.IEnumerable)Call(extra,"GetAllRecords")){
 string name=(string)Call(record,"get_Name");
 Log("extra "+System.Text.Json.JsonSerializer.Serialize(new{seq,name,address=Call(record,"get_ModbusAddress")}));
 File.WriteAllBytes(args[1]+"."+(seq++),(byte[])Call(record,"get_Data"));
 }
 Log("PRG "+bytes.Length);
 File.WriteAllBytes(args[1],bytes);
 }
}
