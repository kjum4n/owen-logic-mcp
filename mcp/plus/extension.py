"""Local offline OWEN tools. Table2FBD 1.0, Risele/OWL-table, 0BSD."""
import sys, json, zipfile, shutil, tempfile, subprocess, struct, re, ipaddress, time, os
from pathlib import Path
BASE=Path(__file__).resolve().parent
sys.path.append(str(BASE/'deps'))
from save_titles import repair_bytes, title_slots
from generation_service import generate_table
from table_schema import matrix_table,read_table,identifier
from verify_fbd import CompiledDiagram
from st_generator import evaluate_st

def need(condition,message):
    if not condition: raise ValueError(message)

def checkzip(z):
    need(len(z.namelist())==len(set(z.namelist())) and sum(i.file_size for i in z.infolist())<=256*1024**2,'Duplicate entries or oversize archive')

def folder(a):
    p=Path(a['output_dir'])
    need(p.is_absolute(),'Use absolute output_dir')
    p.mkdir(parents=True,exist_ok=True)
    return Path(tempfile.mkdtemp(prefix='owen_scratch_',dir=p))

def package(path):
    p=Path(path).resolve(strict=True)
    need(p.suffix.lower() in ('.tple','.fbst','.owle'),'Expected .tple/.fbst/.owle')
    with zipfile.ZipFile(p) as z:
        checkzip(z)
        if p.suffix.lower()=='.owle':
            return json.loads(z.read('StFunctionBlocks')),None
        m=json.loads(z.read('MetaData'))
        d=json.loads(z.read('Template'))
        need(d and not m.get('HasPassword'),'Empty or protected')
        st=p.suffix.lower()=='.fbst'
        need(isinstance(d,list if st else dict),'Wrong template type')
        need(not any(x.get('Password') for x in (d if st else d.values())),'Protected block')
        ids=[x['Id'] for x in d] if st else list(d)
        root=m['MetaData']['FunctionBlockUniqueId'] if st else m['ComponentMetaData']['UniqueId']
        need(root in ids and len(set(ids))==len(ids),'Broken root or duplicate ID')
        return d,root

def block(b,source=False):
    def ports(side):
        names=b.get(side+'Names') or []
        codes=b.get(side+'DataTypes') or []
        return [{'name':n,'type':{3:'UDINT',4:'REAL',6:'BOOL'}.get(t,t)} for n,t in zip(names,codes,strict=True)]
    result=dict(name=b['Name'],id=b['Id'],inputs=ports('Input'),outputs=ports('Output'),protected=bool(b.get('Password')),instances=b.get('FbInstances') or [])
    if source and not result['protected']:result['source']=b.get('SourceCode')
    return result

def inspect(a):
    d,root=package(a['path'])
    need(isinstance(d,list),'Expected ST')
    rows=[block(b,a.get('source')) for b in d if not a.get('name') or b['Name']==a['name']]
    need(rows,'No matching ST blocks')
    return dict(root=root,count=len(rows),blocks=rows)

def powershell_executable():
    # Optional, trusted local installation override. Never require this ignored file.
    try:
        candidate=Path((BASE/'pwsh.path').read_text(encoding='utf-8-sig').strip())
        if candidate.is_absolute() and candidate.name.lower()=='pwsh.exe' and candidate.is_file():
            return str(candidate)
    except (OSError, UnicodeError, ValueError):
        pass
    discovered=shutil.which('pwsh')
    if discovered:return discovered
    program_files=os.environ.get('ProgramFiles')
    if program_files:
        candidate=Path(program_files)/'PowerShell/7/pwsh.exe'
        if candidate.is_file():return str(candidate)
    return 'pwsh.exe'

def native(a):
    p=Path(a['path']).resolve(strict=True)
    need(p.suffix.lower() in ('.tple','.fbst'),'Macro required')
    with tempfile.TemporaryDirectory() as tmp:
        copy=Path(tmp)/('check'+p.suffix)
        shutil.copyfile(p,copy)
        d,_=package(copy)
        if isinstance(d,list):
            exe=powershell_executable()
            cmd=[exe,'-NoProfile','-NonInteractive','-File',str(BASE/'tools/check_st_import.ps1'),str(copy)]
            marker='OWEN_BLOCK_CREATED'
        else:
            cmd=[str(BASE/'native/owen_fbd.exe'),str(copy)]
            marker='LIBRARY_ELEMENT_CREATED'
        r=subprocess.run(cmd,cwd=tmp,capture_output=True,encoding='utf8',errors='replace',timeout=35,creationflags=subprocess.CREATE_NO_WINDOW)
        need(r.returncode==0 and r.stdout.count(marker)==len(d),(r.stderr+r.stdout)[:1800] or 'Native import failed')
        return dict(created=len(d),log=r.stdout[:4000],compiled=False)

def generate(a):
    name=identifier(a['name'],'Name')
    need(re.fullmatch(r'\w+',name),'Invalid name')
    if a.get('xlsx'):
        with zipfile.ZipFile(a['xlsx']) as z:checkzip(z)
        t=read_table(a['xlsx'],a.get('sheet'))
    else:
        fields=a['fields']
        need(all(len(f)==3 for f in fields) and all(len(r)==len(fields) for r in a['rows']),'Wrong column count')
        t=matrix_table(fields,[[int(v) if type(v)==bool else v for v in r] for r in a['rows']])
    need(0<len(t.rows)<=500 and len(t.fields)<=64,'Table size exceeded')
    step=a.get('step') or None
    base=folder(a)/name
    res=generate_table(t,base,name=name,group_step=step,st_group_step=step)
    f,s=base.with_suffix('.tple'),base.with_suffix('.fbst')
    fd,uid=package(f)
    sd,_=package(s)
    graph=CompiledDiagram(fd,uid)
    expected={r['key']:r['values'] for r in t.rows}
    keys=set(expected)|{0,4294967295}|{k+1 for k in expected if k<4294967295}
    samples=[]
    for k in sorted(keys):
        x=graph.evaluate(k)
        y=evaluate_st(sd,name,k)
        want={n:0 for n,_ in t.outputs}
        if k in expected:want.update(expected[k],Valid=True)
        need(x==y==want,f'Mismatch at ID {k}')
        if len(samples)<10:samples.append([k,x])
    return dict(files=res['results'],matched=len(keys),samples=samples,native=[native({'path':p}) for p in (f,s)] if a.get('native',True) else [])

def check_titles(a):
    p=Path(a['path'])
    need(p.is_absolute() and p.suffix.lower() in ('.owle','.tple'),'Absolute OWLE or TPLE path required')
    part='Project' if p.suffix.lower()=='.owle' else 'Template'
    with zipfile.ZipFile(p) as z:
        checkzip(z)
        docs=json.loads(z.read(part))
        need(isinstance(docs,dict) and docs,'Expected diagram documents')
        need(all(isinstance(d,dict) and not d.get('Password') and not d.get('HasPassword')
                 and not (d.get('DocumentModel') or {}).get('KeyFileName') for d in docs.values()),
             'Protected projects are unsupported')
        if 'MetaData' in z.namelist():
            need(not json.loads(z.read('MetaData')).get('HasPassword'),'Protected template')
        report=title_slots(docs,repair='output_dir' in a)
        if report['repaired']:
            out=folder(a)/p.name
            with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as w:
                for k in z.namelist():
                    w.writestr(k,json.dumps(docs,ensure_ascii=False,allow_nan=False) if k==part else z.read(k))
            with zipfile.ZipFile(out) as w:
                need(w.testzip() is None and json.loads(w.read(part))==docs
                     and all(w.read(k)==z.read(k) for k in z.namelist() if k!=part),'Readback failed')
            report['copy']=str(out)
        return report


def merge(a):
    p=Path(a['project']).resolve(strict=True)
    need(p.suffix.lower()=='.owle','Expected .owle')
    macro=Path(a['path'])
    need(macro.suffix.lower() in ('.tple','.fbst'),'Macro required')
    d,root=package(macro)
    st=isinstance(d,list)
    entry='StFunctionBlocks' if st else 'Project'
    with zipfile.ZipFile(p) as z:
        checkzip(z)
        data=json.loads(z.read(entry)) if entry in z.namelist() else []
        need('Project' in z.namelist() and isinstance(data,type(d)),'Unsupported project')
        def index(group):
            if st:return [(b['Id'],b['Name']) for b in group]
            return [(k,b['MetaData']['ComponentMetaData']['Name']) for k,b in group.items() if b['DocumentModel'].get('DevValue')=='Macro']
        names={n.casefold() for _,n in index(data)}
        ids={b['Id'] for b in data} if st else set(data)
        added=index(d)
        need(len(added)==len(d),'Non-macro document')
        for i,n in added:
            need(i not in ids and n.casefold() not in names,'ID/name conflict '+n)
            ids.add(i)
            names.add(n.casefold())
        if st:data.extend(d)
        else:data.update(d)
        if not st:title_slots(data,repair=True)
        project_data=repair_bytes(z.read('Project')) if st else None
        out=folder(a)/p.name
        with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as w:
            for n in z.namelist():
                if n!=entry:w.writestr(n,project_data if n=='Project' else z.read(n))
            w.writestr(entry,json.dumps(data,ensure_ascii=False,allow_nan=False))
        with zipfile.ZipFile(out) as w:
            need(w.testzip() is None and json.loads(w.read(entry))==data and all(w.read(n)==(project_data if n=='Project' else z.read(n)) for n in z.namelist() if n!=entry),'Readback failed')
    return dict(path=str(out),added=added,root=root,wired=False,compiled=False)

def bus(a,write=False):
    from pymodbus.client import ModbusTcpClient,ModbusSerialClient
    unit=a['unit']
    addr=a['address']
    count=a.get('count',1)
    rounds=a.get('samples',1)
    need(1<=unit<=247 and 0<=addr<=65535 and 1<=count<=125 and addr+count<=65536 and 1<=rounds<=10,'Invalid address/count/unit/samples')
    need(bool(a.get('ip'))!=bool(a.get('com')),'Specify exactly one IP or COM')
    if a.get('ip'):
        ip=ipaddress.ip_address(a['ip'])
        need(ip.is_private and not ip.is_unspecified and not ip.is_multicast,'Local IP required')
        target=f"{ip}:{a.get('port',502)}"
        c=ModbusTcpClient(str(ip),port=a.get('port',502),timeout=2,retries=0)
    else:
        target=a['com']
        need(re.fullmatch('COM[1-9][0-9]*',target),'Invalid COM')
        c=ModbusSerialClient(target,baudrate=a['baud'],parity=a['parity'],stopbits=a['stopbits'],timeout=2,retries=0)
    if write:
        need(count==rounds==1 and a.get('area','holding')=='holding' and 0<=a['value']<=65535,'Single holding register only')
        phrase=f"WRITE {target} {unit} {addr} {a['expected']}->{a['value']}"
        if a.get('confirm')!=phrase:return dict(executed=False,confirmation=phrase)
    def read():
        fn=c.read_input_registers if a.get('area')=='input' else c.read_holding_registers
        r=fn(addr,count=count,device_id=unit)
        need(not r.isError() and len(r.registers)==count,str(r))
        return r.registers
    try:
        need(c.connect(),'Connection failed')
        if write:
            need(read()==[a['expected']],'Current value differs, write cancelled')
            try:
                r=c.write_register(addr,a['value'],device_id=unit)
                need(not r.isError() and read()==[a['value']],'Readback mismatch')
            except Exception as e:raise RuntimeError('Write outcome uncertain, check before retry: '+str(e))
            return dict(executed=True,verified=True,value=a['value'])
        log=[]
        for i in range(rounds):
            if i:time.sleep(.3)
            log.append(dict(timestamp=time.time(),registers=read()))
        return dict(target=target,unit=unit,address=addr,log=log)
    finally:c.close()

def rules(a):

    n=a['bits']
    need(1<=n<=8 and len(a['patterns'])<=256,'1..8 bits, max 256 patterns')
    need(all(re.fullmatch('[01X]{'+str(n)+'}',x) for x in a['patterns']),'Bad pattern')
    rows=[]
    for k in range(1<<n):
        bits=format(k,f'0{n}b')[::-1]
        hit=any(all(x=='X' or x==y for x,y in zip(p,bits)) for p in a['patterns'])
        rows.append([k,int(hit),int(not hit)])
    return generate(dict(a,fields=[['Packed bits','ID','Bits'],['Direct','BOOL','Q'],['Inverse','BOOL','NQ']],rows=rows,step=16 if n>4 else 0))

def install(m):
    S={'type':'string'}
    B={'type':'boolean'}
    I={'type':'integer'}
    A={'type':'array','items':{'type':'array'}}
    P={'path':S}
    O={'name':S,'output_dir':S,'native':B}
    M=dict(ip=S,port=I,com=S,baud=I,parity={'enum':['N','E','O'],'type':'string'},stopbits=I,unit=I,address=I)
    funcs={}
    def add(key,desc,props,req,fn):
        key='owen_logic_'+key
        funcs[key]=fn
        m.TOOLS.append(dict(name=key,description=desc,inputSchema=dict(type='object',properties=props,required=req.split(),additionalProperties=False)))
    add('check_save_titles','Inspect ST and macro instance title slots for OWEN Logic save errors. Without output_dir only report. With output_dir repair a fresh OWLE/TPLE copy if needed. No IDE launch.',dict(P,output_dir=S),'path',check_titles)
    add('native_macro_check','Read trusted .tple or .fbst with installed Owen DLLs without GUI. No compilation.',P,'path',native)
    add('st_blocks','Inspect .fbst or .owle ST ports, instances and optional source. Filter by name.',dict(P,source=B,name=S),'path',inspect)
    add('table_macros','Generate verified .tple and .fbst in new directory. Use xlsx or fields [[title,ID,inputName],[title,BOOL/REAL/UDINT,outputName],...] and rows [[0,1],...]. step=0 single. Native check default true.',dict(O,fields=A,rows=A,xlsx=S,sheet=S,step=I),'name output_dir',generate)
    add('bool_macros','Generate table macros with packed UDINT Bits, I1 least significant. 1..8 bits. Patterns like 11X,1X1,X11 set Q, else NQ. Exhaustive check.',dict(O,bits=I,patterns={'type':'array','items':S}),'name output_dir bits patterns',rules)
    add('macro_add_copy','Add .tple or .fbst library definitions to new .owle copy, reject conflicts. No wiring or compilation.',dict(P,project=S,output_dir=S),'project path output_dir',merge)
    add('pr103_read','Explicit authorized local IP TCP or COM RTU (baud parity stopbits). Read 1..125 raw registers, zero-based, 1..10 samples.',dict(M,count=I,samples=I,area={'type':'string','enum':['input','holding']}),'unit address',bus)
    add('pr103_write_one','Preview by default. FC06 single holding register only on explicit user instruction for exact device/address/value. Require expected old value and confirmation, read back. No automatic retry.',dict(M,expected=I,value=I,confirm=S),'unit address expected value',lambda a:bus(a,True))
    original=m.call_tool
    def call(name,arguments):
        if name not in funcs:return original(name,arguments)
        return m.tool_result(funcs[name](arguments or {}))
    m.call_tool=call
    meta=m.summarize_vendor_component_metadata
    tpl=m.summarize_vendor_template_payload
    def metadata(v):
        if isinstance(v,dict) and (v.get('MetaData') or {}).get('FunctionBlockUniqueId'):
            return dict(parseable=True,name=v.get('Name'),unique_id=v['MetaData']['FunctionBlockUniqueId'],has_password=v.get('HasPassword'),metadata_inputs_count=len(v.get('InputVariableNames') or []),metadata_outputs_count=len(v.get('OutputVariableNames') or []))
        return meta(v)
    def template(v):
        if isinstance(v,list) and v and all(isinstance(b,dict) and 'SourceCode' in b and 'Id' in b for b in v):
            return dict(parseable=True,document_count=len(v),blocks=[block(b) for b in v[:50]])
        return tpl(v)
    m.summarize_vendor_component_metadata=metadata
    m.summarize_vendor_template_payload=template
    status=m.capability_status
    def report():
        r=status()
        r['pr103_extension']=list(funcs)
        r['implemented_scope']['pr103_extension']=['Native FBD and ST macro checks, library merge, verified table generation','Explicit Modbus TCP/RTU read and guarded single register write']
        r['not_yet_implemented']['live_device_executors']=['Full proprietary device session']+r['not_yet_implemented']['live_device_executors'][1:]
        return r
    m.capability_status=report
    m.SERVER_VERSION+='+pr103.1'
