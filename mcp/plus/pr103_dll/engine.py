import json,struct,zipfile,subprocess,tempfile,hashlib,shutil
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent

def check(ok,s):
    if not ok:raise ValueError(s)
def raw(x,t):
    if t==4:return struct.unpack('<I',struct.pack('<f',float(x)))[0]
    check(t in (0,3,6) and int(x)==x and 0<=x<=(4294967295 if t==3 else 1),f'Invalid value {x} for type {t}')
    return int(x)
def value(x,t):
    if t==4:return struct.unpack('<f',struct.pack('<I',x))[0]
    return x if t==3 else bool(x&1)
def model(e):
    return e.get('ElementBlockStoreModel',e.get('ElementBlockModel',e))['ElementModel']
class Plan:
    def __init__(self,blocks):
        self.st={b['Id']:b for b in blocks}
        self.ops=[]
        self.mem=[]
        self.names={}
        self.inputs={}
        self.outputs=[]
        self.stats=Counter()
        self.order=[]
    def cell(self,t,x=0,name=None):
        i=len(self.mem)
        self.mem.append(raw(x if x is not None else 0,t))
        if name:self.names[name]=(i,t)
        return i
    def call(self,b,src,dst):
        check(not b.get('FbInstances') and all(not x.get('Start') or (len(x['Start'])==len(x['End'])==1 and 1<=x['End'][0]-x['Start'][0]+1<=65536 and b['VariableIndexes'][i] not in b['InputVariableIndexes']+b['OutputVariableIndexes']) for i,x in enumerate(b.get('ArrayRanges') or [])) and not any(b.get('DefaultValues') or []),'Unsupported external or multidimensional arrays, nested FB or nonzero initialization in '+b['Name'])
        check(len(src)==len(b['InputNames']) and len(dst)==len(b['OutputNames']),'ST arity '+b['Name'])
        self.ops.append([-2,src,dst,b['Id']])
        self.stats['ST']+=1
    def single(self,b):
        i=[self.cell(t,name=n) for n,t in zip(b['InputNames'],b['InputDataTypes'])]
        self.inputs=self.names.copy()
        self.outputs=b['OutputNames']
        self.call(b,i,[self.cell(t,name=n) for n,t in zip(self.outputs,b['OutputDataTypes'])])
    def graph(self,docs,key,external=None,depth=0):
        check(depth<=12 and len(self.ops)<100000,'Excessive nesting')
        m=docs[key]['DocumentModel']
        es=m['Elements']
        cells={}
        for v in m.get('Variables',[]):
            vm=v['VariableModel']
            cells[vm['UniqueId']]=self.cell(v.get('DataType',3),vm.get('DefaultValue'),v.get('Name') if not depth else None)
        wires={}
        for c in m['ConnectorModels']:
            w=c['ConnectorModel']
            check(w['ToPortUId'] not in wires,'Multiple drivers')
            wires[w['ToPortUId']]=w['FromPortUId']
        def ports(e,side):return [p for p in model(e)['Ports'] if p['PortType']==side]
        drivers={p['UniqueId']:e for e in es for p in ports(e,1)}
        used=set()
        busy=set()
        result={}
        def pin(p):
            uid=wires[p['UniqueId']]
            visit(drivers[uid])
            return result[uid]
        def variable(e,p):
            uid=e['VariableInfoUId']
            if uid not in cells:
                name=('net.' if e['Discriminator'] in (33,34) else 'var.')+model(e)['Title']
                cells[uid]=self.cell(p['DataType'],e.get('DefaultValue',0),name if not depth else None)
                if not depth and e['Discriminator']==33:self.inputs[name]=self.names[name]
            if not depth and e['Discriminator']==33:
                name='net.'+model(e)['Title']
                self.inputs[name]=self.names[name]=(cells[uid],p['DataType'])
            return cells[uid]
        retain={v['VariableModel']['UniqueId'] for v in m.get('Variables',[]) if v.get('IsRetain')}
        writers={e['VariableInfoUId']:e for e in es if e['Discriminator']==7 and e.get('StoreMode')==0 and e['VariableInfoUId'] not in retain}
        done=set()
        def visit(e):
            uid=model(e)['UniqueId']
            if uid in used:return
            check(uid not in busy,'Direct feedback cycle '+uid)
            busy.add(uid)
            k=e['Discriminator']
            p,q=ports(e,0),ports(e,1)
            title=model(e)['Title']
            src=[pin(x) for x in p]
            dst=[self.cell(x['DataType']) for x in q]
            if model(e).get('IsInvertOutput') and model(e).get('FbType')!=14:raise ValueError('Unsupported inversion '+title)
            if k==38:dst=[external[uid]]
            elif k==29:dst=[self.cell(q[0]['DataType'],e['Value'])]
            elif k==2:
                dst=[self.cell(q[0]['DataType'],name=title)]
                self.inputs[title]=self.names[title]
            elif k in (1,33):
                writer=writers.get(e['VariableInfoUId']) if k==1 else None
                if writer is not None:
                    port=ports(writer,0)[0]['UniqueId']
                    if port in wires and model(drivers[wires[port]])['UniqueId'] not in busy:
                        store(writer)
                self.ops.append([-1,[variable(e,q[0])],dst])
            elif k==37:
                check(e['MacroUniqueId'] in docs,'Missing macro '+title)
                self.stats['macro']+=1
                if not depth:self.order.append(title)
                sub=self.graph(docs,e['MacroUniqueId'],{x['ElementOwnerUId']:i for x,i in zip(p,src)},depth+1)
                dst=[sub[x['ElementOwnerUId']] for x in q]
            elif k==41:
                self.order.append(title)
                b=self.st[e['FunctionBlockUId']]
                for side in ['Input','Output']:
                    check(e['FunctionalBlocksDirectorStoreModel'][side+'Names']==b[side+'Names'],'Stale ST interface '+title)
                self.call(b,src,dst)
            elif k in (18,19,21,22,24):
                fb=model(e)['FbType']
                check(fb in (4,5,6,7,8,14,20,24,25,32,33,34,43,44,46,47,48,49,52,53) and len(dst)==1 and len(src)==(1 if fb in (14,43,52,53) else 3 if fb==20 else 2),'Unsupported FBD '+title)
                self.ops.append([fb,src,dst,q[0]['DataType']==0])
                self.stats['FBD']+=1
            else:raise ValueError('Unsupported element '+str(k))
            for x,i in zip(q,dst,strict=True):result[x['UniqueId']]=i
            busy.remove(uid)
            used.add(uid)
        terminal={}
        sinks=[e for e in es if e['Discriminator'] in (7,34,39,3)]
        def store(e):
            uid=model(e)['UniqueId']
            if uid in done:return
            done.add(uid)
            k=e['Discriminator']
            p=ports(e,0)[0]
            if k==3 and p['UniqueId'] not in wires:return
            i=pin(p)
            if k==39:terminal[model(e)['UniqueId']]=i
            else:
                if k==3:
                    name=model(e)['Title']
                    self.outputs.append(name)
                    dest=self.cell(p['DataType'],name=name)
                else:dest=variable(e,p)
                self.ops.append([-1,[i],[dest]])
        for e in sorted(sinks,key=lambda x:(0,x['OrderExecution']) if 'OrderExecution' in x else (1,0)):
            store(e)
        for e in es:
            if e['Discriminator'] not in (7,34,39,3):visit(e)
        return terminal

def execute(a,mode):
    src=Path(a['path']).resolve(strict=True)
    check(src.suffix.lower() in ('.owle','.fbst') and src.stat().st_size<64000000,'Expected local .owle or .fbst')
    with tempfile.TemporaryDirectory(prefix='pr103_scratch_') as tmp:
        tmp=Path(tmp)
        cp=tmp/('copy'+src.suffix)
        shutil.copyfile(src,cp)
        sha=hashlib.sha256(cp.read_bytes()).hexdigest()
        with zipfile.ZipFile(cp) as z:
            check(sum(i.file_size for i in z.infolist())<180000000 and len(set(z.namelist()))==len(z.namelist()),'Archive too large or ambiguous')
            blocks=json.loads(z.read('StFunctionBlocks' if src.suffix.lower()=='.owle' else 'Template'))
            check(blocks and all(not b.get('Password') and b.get('SourceCode') for b in blocks),'Missing or protected ST')
            docs=json.loads(z.read('Project')) if mode in ('scan','plan') else None
        p=Plan(blocks)
        req={}
        summary=dict(scope=mode,sha256=sha,device_binary=False,gui=False,device_connection=False)
        if docs:
            roots=[k for k,v in docs.items() if v['DocumentModel']['DevValue'].startswith('ПР103')]
            check(len(roots)==1 and not any(v.get('Password') for v in docs.values()),'Expected one unprotected PR103 project')
            summary.update(target=docs[roots[0]]['DocumentModel']['DevValue'],limits='Experimental FBD schedule by output order and variable dependencies. No hardware, communication, persistence or firmware timing. ST and FBD computations use Owen DLLs.')
            p.graph(docs,roots[0])
            summary.update(counts=dict(p.stats),operations=len(p.ops),outputs=p.outputs,inputs=list(p.inputs)[:300],order=p.order)
        if mode=='block':
            b=next((b for b in blocks if b['Name']==a['block']),None)
            check(b,'Block not found')
            p.single(b)
        if mode in ('block','scan'):
            watch=a.get('watch') or p.outputs
            check(all(n in p.names for n in watch),'Unknown watch name '+str([n for n in watch if n not in p.names]))
            steps=a['steps']
            check(1<=len(steps)<=200 and 1<=len(watch)<=128,'1..200 steps, 1..128 watched names')
            period=a.get('period_ms',10)
            check(type(period)==int and 1<=period<=1000000,'Invalid cycle time')
            for name,x in a.get('initial',{}).items():
                i,t=p.names[name]
                p.mem[i]=raw(x,t)
            def changes(row):
                check(set(row)<=set(p.inputs),'Unknown inputs '+str(set(row)-set(p.inputs)))
                return [[p.inputs[k][0],raw(v,p.inputs[k][1])] for k,v in row.items()]
            req=dict(steps=[[(i+1)*period,changes(s)] for i,s in enumerate(steps)],watch=[p.names[n][0] for n in watch],initial=p.mem,ops=p.ops)
        request=tmp/'request.json'
        request.write_text(json.dumps(req,allow_nan=False),encoding='utf8')
        cmd=[str(ROOT/'bin/Debug/net6.0-windows/Bridge.exe'),str(cp),str(request)]
        if a.get('output_dir'):cmd.append(str(tmp/'ST.zip'))
        proc=subprocess.run(cmd,cwd=tmp,capture_output=True,encoding='utf8',errors='replace',timeout=42,creationflags=subprocess.CREATE_NO_WINDOW)
        check(proc.returncode==0,proc.stderr[:1800] or 'DLL worker failed')
        r=json.loads(proc.stdout)
        names={b['Id']:b['Name'] for b in blocks}
        for e in r.get('errors',[]):e['block']=names.get(e.get('SourceFileId'))
        if not r['ok']:return dict(summary,**r)
        for n in r['networks']:n['block']=names.get(n['source'])
        summary.update(ok=True,st_networks=len(r['networks']),pcode_bytes=sum(n['bytes'] for n in r['networks']))
        if mode in ('block','scan'):
            summary['trace']=[dict(ms=(i+1)*period,values={n:value(x,p.names[n][1]) for n,x in zip(watch,row,strict=True)}) for i,row in enumerate(r['trace'])]
        else:summary['networks']=r['networks']
        if a.get('output_dir'):
            folder=Path(a['output_dir'])
            check(folder.is_absolute(),'Use absolute output_dir')
            folder.mkdir(exist_ok=True,parents=True)
            dest=Path(tempfile.mkdtemp(dir=folder,prefix='pr103_'))
            shutil.copyfile(tmp/'ST.zip',dest/'ST.zip')
            if docs:(dest/'plan.json').write_text(json.dumps(dict(ops=p.ops,initial=p.mem,names=p.names),ensure_ascii=False),encoding='utf8')
            summary['artifacts']=str(dest)
            (dest/'report.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
        return summary

def install(m):
    original=m.call_tool
    modes={}
    for mode,desc in {
        'compile':'Compile all ST sources of .owle or .fbst via Owen STLanguage DLL. Optional output_dir saves ST P-code, not a firmware image.',
        'plan':'Experimental PR103 FBD execution plan and native ST compile. Optional output_dir saves plan and ST P-code. No device binary.',
        'block':'Run named scalar ST block via Owen DLL. Steps are input dictionaries, omitted inputs hold. Time begins at period_ms, date 2026-01-01.',
        'scan':'Experimental .owle PR103 scans using Owen ST and Simulator DLLs. Schedule by output order and variable dependencies. Steps set input names, initial sets variables, watch selects names. No device I/O or timing equivalence.'
    }.items():
        key='owen_logic_pr103_'+mode
        modes[key]=mode
        props=dict(path=dict(type='string'),output_dir=dict(type='string'))
        req=['path']
        if mode in ('block','scan'):
            props.update(steps=dict(type='array',items=dict(type='object')),watch=dict(type='array',items=dict(type='string')),period_ms=dict(type='integer'),initial=dict(type='object'))
            req.append('steps')
        if mode=='block':
            props.update(block=dict(type='string'))
            req.append('block')
        m.TOOLS.append(dict(name=key,description=desc,inputSchema=dict(type='object',properties=props,required=req,additionalProperties=False)))
    def dispatch(name,arguments):
        if name in modes:return m.tool_result(execute(arguments,modes[name]))
        return original(name,arguments)
    m.call_tool=dispatch
    previous=m.capability_status
    def status():
        r=previous()
        r['pr103_extension']+=list(modes)
        r['implemented_scope']['pr103_extension'].append('ST P-code compile, scalar ST simulation, experimental PR103 graph scans via DLL. No device linking.')
        return r
    m.capability_status=status
    m.SERVER_VERSION='0.73.67+pr103.2'
