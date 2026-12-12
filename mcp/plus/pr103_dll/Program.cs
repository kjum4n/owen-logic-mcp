using System.IO;
using Owen.ProgrammableRelay;
using Json=System.Text.Json.JsonElement;
using Simulation=Owen.STLanguage.Application.Simulation.SimulateFunctionBlockService;
using System.IO.Compression;
using System.Reflection;
using System.Text.Json;
using Ninject;
using DomainTemplates;
using Owen.STLanguage.Infrastructure.Adapters;
using Owen.STLanguage.Domain;
using Owen.STLanguage.Application.Simulation;
using Owen.STLanguage.Application.BoundaryObjects;
using CommandProcessor;
using SimulationVariable=STContext.Messages.SimulationVariable;
class Program {
 const string dir="C:/Program Files/Owen/Owen Logic";
 [STAThread] static int Main(string[] args){
 AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{
 foreach(var sub in new[]{"","ST","InputOutputModules"}){
 var path=Path.Combine(dir,sub,new AssemblyName(e.Name).Name+".dll");
 if(File.Exists(path))return Assembly.LoadFrom(path);}
 return null;};
 try{Run(args);return 0;}catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
 }
 static void Run(string[] args){
 using var z=ZipFile.OpenRead(args[0]);
 var blocks=JsonSerializer.Deserialize<JsonElement[]>((z.GetEntry("StFunctionBlocks")??z.GetEntry("Template")).Open());
 var k=new StandardKernel((Ninject.Modules.INinjectModule)Activator.CreateInstance(Assembly.LoadFrom(dir+"/ST/STEditor.dll").GetType("Owen.STEditor.InjectModule"),true));
 k.Bind<IEventAggregator>().To<EventAggregator>().InSingletonScope();
 var module=k.Get<CompilationModule>();
 var sources=blocks.Select(b=>new UserSourceDocument(b.GetProperty("SourceCode").GetString(),b.GetProperty("Id").GetString(),b.GetProperty("Name").GetString())).ToArray();
 var empty=Array.Empty<UserSourceDocument>();
 module.InitialiseBySources(empty,sources,empty,empty);

 var errors=module.Errors.ToArray();
 if(errors.Length>0){Print(new{ok=false,errors=errors.Take(50),total=errors.Length});return;}
 var result=module.CompileProgram();
 if(result.Errors.Length>0){Print(new{ok=false,errors=result.Errors.Take(50)});return;}
 var networks=result.CompiledNetworks.Select(n=>new{source=n.SourceFile,stack=n.StackSize,bytes=n.Emit().Length,sha=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(n.Emit()))}).ToArray();
 var req=JsonSerializer.Deserialize<Json>(File.ReadAllText(args[1]));
 if(args.Length>2){
 using var target=ZipFile.Open(args[2],ZipArchiveMode.Create);
 int i=0;
 foreach(var n in result.CompiledNetworks){using var file=target.CreateEntry((i++)+".pcode").Open();file.Write(n.Emit());}
 using var meta=target.CreateEntry("networks.json").Open();JsonSerializer.Serialize(meta,networks);
 }
 var trace=new List<object>();
 var sim=k.Get<Simulation>();
 if(req.TryGetProperty("steps",out var steps)){
 var map=blocks.ToDictionary(b=>b.GetProperty("Id").GetString());
 var mem=req.GetProperty("initial").EnumerateArray().Select(v=>v.GetUInt32()).ToArray();
 var program=new ProgramCode(null);
 program.Stack.Depth=8;program.Stack.UseDetailValue=true;
 var actions=new List<Action<uint>>();
 foreach(var ins in req.GetProperty("ops").EnumerateArray()){
 int op=ins[0].GetInt32();
 int[] src=ins[1].Deserialize<int[]>(), dst=ins[2].Deserialize<int[]>();
 if(op==-1){actions.Add(t=>mem[dst[0]]=mem[src[0]]);continue;}
 if(op==-2){
 string id=ins[3].GetString();
 var b=map[id];
 int[] types=b.GetProperty("VariableDataTypes").Deserialize<int[]>(),
 indexes=b.GetProperty("VariableIndexes").Deserialize<int[]>(),
 inputs=b.GetProperty("InputVariableIndexes").Deserialize<int[]>(),
 outputs=b.GetProperty("OutputVariableIndexes").Deserialize<int[]>();
 int Count(int i){
 if(!b.TryGetProperty("ArrayRanges",out var ranges)||ranges.ValueKind!=JsonValueKind.Array||ranges.GetArrayLength()==0)return 1;
 var x=ranges[i];
 if(!x.TryGetProperty("Start",out var start)||start.ValueKind!=JsonValueKind.Array||start.GetArrayLength()==0)return 1;
 return checked(x.GetProperty("End")[0].GetInt32()-start[0].GetInt32()+1);
 }
 var state=indexes.Select((ix,i)=>new SimulationVariable(ix,0,new byte[checked(Count(i)*(types[i] is 0 or 6?1:4))],types[i] is 0 or 6?1:4,id)).ToDictionary(v=>v.VariableIndex);
 actions.Add(t=>{
 try{
 for(int i=0;i<src.Length;i++){
 var v=state[inputs[i]];
 Array.Copy(BitConverter.GetBytes(mem[src[i]]),v.Value,v.Value.Length);}
 var r=sim.Simulate(new SimulateFunctionBlockRequest(state.Values.ToArray(),id,0,t,new DateTime(2026,1,1).AddMilliseconds(t)));
 state=r.Variables.ToDictionary(v=>v.VariableIndex);
 for(int i=0;i<dst.Length;i++){
 var val=state[outputs[i]].Value;
 mem[dst[i]]=val.Length==1?val[0]:BitConverter.ToUInt32(val);}
 }catch(Exception ex){throw new Exception(b.GetProperty("Name").GetString()+" at "+t,ex);}
 });
 continue;}
 var fn=Simulator.Methods.Blocks[(FB)op];
 bool bit=ins[3].GetBoolean();
 actions.Add(t=>{
 foreach(int i in src)program.PushStackValue(BitConverter.GetBytes(mem[i]));
 fn(program,Array.Empty<object>());
 if(program.Stack.Count!=1)throw new InvalidOperationException("Incorrect stack depth "+op);
 mem[dst[0]]=BitConverter.ToUInt32(program.Stack.PopValue()) & (bit?1u:uint.MaxValue);
 });
 }
 int[] watch=req.GetProperty("watch").Deserialize<int[]>();
 foreach(var step in steps.EnumerateArray()){
 uint t=step[0].GetUInt32();
 foreach(var pair in step[1].EnumerateArray())mem[pair[0].GetInt32()]=pair[1].GetUInt32();
 foreach(var run in actions)run(t);
 trace.Add(watch.Select(i=>mem[i]).ToArray());
 }
 }
 Print(new{ok=true,networks,trace});
 }
 static void Print(object data)=>Console.WriteLine(JsonSerializer.Serialize(data));
}
