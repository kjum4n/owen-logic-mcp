import ctypes as c, subprocess,uuid
from pathlib import Path
def launch(args,timeout=40):
    u,k=c.windll.user32,c.windll.kernel32
    name='OwenBuild'+uuid.uuid4().hex
    u.CreateDesktopW.restype=c.c_void_p
    desk=c.c_void_p(u.CreateDesktopW(name,None,None,0,0x1ff,None))
    if not desk.value:raise c.WinError()
    class SI(c.Structure):
        _fields_=[('size',c.c_uint),('reserved',c.c_void_p),('desktop',c.c_wchar_p),('title',c.c_void_p),('params',c.c_uint*8),('reserved2',c.c_void_p),('handles',c.c_void_p*3)]
    class PI(c.Structure):
        _fields_=[('proc',c.c_void_p),('thread',c.c_void_p),('pid',c.c_uint),('tid',c.c_uint)]
    si=SI(c.sizeof(SI),None,name)
    pi=PI()
    try:
        if not k.CreateProcessW(str(args[0]),c.create_unicode_buffer(subprocess.list2cmdline(args)),None,None,False,0x08000000,None,None,c.byref(si),c.byref(pi)):raise c.WinError()
        proc=c.c_void_p(pi.proc)
        k.CloseHandle(c.c_void_p(pi.thread))
        try:
            if k.WaitForSingleObject(proc,int(timeout*1000))!=0:
                k.TerminateProcess(proc,124)
                k.WaitForSingleObject(proc,3000)
                raise TimeoutError('Owen build timeout')
            code=c.c_uint()
            k.GetExitCodeProcess(proc,c.byref(code))
            return code.value
        finally:k.CloseHandle(proc)
    finally:u.CloseDesktop(desk)

import tempfile,shutil,json,hashlib,zipfile,re
from save_titles import title_slots
from .restore import restore
root=Path(__file__).resolve().parent
SUPPORTED_OWEN_VERSIONS={'3.3.379.0', '3.4.381.0'}
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def execute(a,sim):
    source=Path(a['path'])
    if not source.is_absolute() or source.suffix.lower()!='.owle' or source.stat().st_size>64000000:raise ValueError('Expected absolute local .owle path <=64MB')
    folder=Path(a['output_dir']) if a.get('output_dir') else None
    if (not sim and not folder) or (folder and not folder.is_absolute()):raise ValueError('Absolute output_dir required for build')
    with tempfile.TemporaryDirectory(prefix='pr103_native_') as tmp:
        p=Path(tmp)
        copy=p/'project.owle'
        shutil.copyfile(source,copy)
        sha=digest(copy)
        with zipfile.ZipFile(copy) as z:
            if sum(i.file_size for i in z.infolist())>180000000 or len(set(z.namelist()))!=len(z.namelist()):raise ValueError('Archive exceeds limit or duplicate names')
            project=json.loads(z.read('Project'))
            docs=[v for v in project.values() if v['DocumentModel']['DevValue'].startswith('ПР103')]
            if len(docs)!=1 or any(v.get('Password') for v in project.values()):raise ValueError('Expected one unprotected PR103')
            doc=docs[0]
            if doc['DocumentModel'].get('KeyFileName'):raise ValueError('Project key files are unsupported')
            added=restore(doc) if a.get('restore_references') is True else []
            if added:
                copy=p/'restored.owle'
                with zipfile.ZipFile(copy,'w',zipfile.ZIP_DEFLATED) as out:
                    for n in z.namelist():
                        out.writestr(n,json.dumps(project,ensure_ascii=False).encode() if n=='Project' else z.read(n))
        result=dict(ok=False,mode='native_sim' if sim else 'native_build',owen=None,target=doc['DocumentModel']['DevValue'],source_sha256=sha,copy_sha256=digest(copy),restored=len(added),hardware_verified=False)
        # These fields belong to the authoring file, not to the loaded compiler.
        result['save_titles']=title_slots(project)
        if result['save_titles']['missing']:
            result['save_warning']='Missing block title. Use owen_logic_check_save_titles with output_dir before saving in the IDE.'
        model=doc['DocumentModel']
        result['project_versions']={
            'created':model.get('ApplicationVersionCreated'),
            'last_saved':model.get('LastChangingApplicationVersion'),
        }
        target=p/('sim.json' if sim else 'default.prg')
        args=[root/'bin/Debug/net6.0-windows/Native.exe',copy,target]
        if sim:
            steps=a['steps']
            watch=a['watch']
            period=a.get('period_ms',10)
            if not 1<=len(steps)<=200 or not 1<=len(watch)<=128 or type(period)!=int or not 1<=period<=1000:raise ValueError('Expected 1..200 steps, 1..128 watch names, 1..1000 ms')
            if any(not re.fullmatch('I[1-9][0-9]?',n) or type(v)!=bool for step in steps for n,v in step.items()):raise ValueError('Only digital inputs I1 etc., boolean values')
            req=p/'req.json'
            req.write_text(json.dumps(dict(steps=steps,watch=watch,period_ms=period)),encoding='utf8')
            args.append(req)
        try:code=launch(args,180)
        except TimeoutError:code=124
        log=p/(target.name+'.log')
        lines=log.read_text(encoding='utf-8-sig').splitlines() if log.exists() else []
        result['unchanged']=digest(source)==sha
        if not result['unchanged']:raise ValueError('Source changed externally')
        for line in lines:
            if line.startswith('memory '):result['memory']=json.loads(line[7:])
        versions=[s.split(' ',1)[1] for s in lines if s.startswith('owen_version ')]
        if versions and len(set(versions))==1:result['owen']=versions[0]
        saved=result['project_versions']['last_saved']
        result['last_saved_differs_from_owen']=(saved!=result['owen'] if saved and result['owen'] else None)
        if code==5 or (result['owen'] is not None and result['owen'] not in SUPPORTED_OWEN_VERSIONS):
            return dict(result,exit_code=code,error='Unsupported Owen Logic version',details=lines[-3:])
        if result['owen'] not in SUPPORTED_OWEN_VERSIONS or code or not target.is_file() or 'offline' not in lines:
            result.update(exit_code=code,details=lines[-14:],error='Timeout' if code==124 else 'Owen Logic failed')
            if any('AddByStatusVariable' in s or 'AddByPollVariable' in s for s in lines):result['hint']='Inspect Modbus external references. Optional restore_references rebuilds missing bindings on a copy.'
            return result
        if sim:
            data=json.loads(target.read_text(encoding='utf8'))
            result.update(trace=data['trace'],variables=data['variables'],unavailable=[n for n in watch if n not in data['trace'][0]['values']])
            if any(x['ms']!=(i+1)*period for i,x in enumerate(data['trace'])) or len(steps)!=len(data['trace']):raise ValueError('Unexpected simulator time sequence')
            result['ok']=not result['unavailable']
        else:
            if not target.stat().st_size or 'compiled' not in lines or 'memory' not in result:raise ValueError('Incomplete compiler result')
            from collections import Counter
            builder=p/'default.prg.builder.log'
            if builder.exists():
                loglines=builder.read_text(encoding='cp866',errors='replace').splitlines()
                result['warnings']=dict(Counter(x.strip() for x in loglines if x.strip().lower().startswith('warning')))
                result['warning_context']={'language_130_no_default':sum(1 for i,x in enumerate(loglines) if 'No strings for=130 language' in x and any('No [STRINGS]' in y for y in loglines[i+1:i+9])),'autoparam_options':sum('No [AUTOPARAM] sections, goto OPTIONS' in x for x in loglines)}
                if any(re.match(r'^\s*(error|fatal|failed)\b',x,re.I) for x in loglines):raise ValueError('Builder reported an error')
            result.update(ok=True,bytes=target.stat().st_size,sha256=digest(target),extras=[json.loads(s[6:]) for s in lines if s.startswith('extra ')])
        if folder:
            folder.mkdir(parents=True,exist_ok=True)
            dest=Path(tempfile.mkdtemp(prefix='pr103_',dir=folder))
            for f in p.glob(target.name+'*'):
                shutil.copyfile(f,dest/f.name)
            if added:
                shutil.copyfile(copy,dest/copy.name)
                (dest/'references.json').write_text(json.dumps(added,indent=2),encoding='utf8')
            result['artifacts']=str(dest)
            (dest/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        return result
def compare(a):
    from pr103_dll import engine
    if not a.get('watch') or len(set(a['watch']))!=len(a['watch']):raise ValueError('Select unique watch names')
    if a.get('restore_references') or a.get('initial'):raise ValueError('Use one prepared project without overrides')
    n=execute(a,True)
    if not n.get('ok'):return dict(ok=False,native=n)
    e=engine.execute(a,'scan')
    if not e.get('ok'):return dict(ok=False,experimental=e)
    if n['source_sha256']!=e['sha256']:raise ValueError('Project changed between runs')
    mismatches={k:[] for k in a['watch']}
    for u,v in zip(n['trace'],e['trace'],strict=True):
        if u['ms']!=v['ms']:raise ValueError('Time mismatch')
        for k in mismatches:
            x,y=u['values'][k],v['values'][k]
            if x!=y:mismatches[k].append(dict(ms=u['ms'],native=x,experimental=y))
    report=dict(ok=True,match=not any(mismatches.values()),sha256=e['sha256'],cycles=len(n['trace']),period_ms=a.get('period_ms',10),mismatch_counts={k:len(v) for k,v in mismatches.items()},first_difference={k:v[0] for k,v in mismatches.items() if v},hardware_verified=False)
    if n.get('artifacts'):
        report.update(native_dir=n['artifacts'],experimental_dir=e['artifacts'])
        (Path(n['artifacts'])/'compare.json').write_text(json.dumps(dict(report,steps=a['steps'],differences=mismatches),indent=2,ensure_ascii=False),encoding='utf8')
    return report

def install(m):
    names=['owen_logic_pr103_native_build','owen_logic_pr103_native_sim']
    for i,name in enumerate(names):
        props=dict(path=dict(type='string'),output_dir=dict(type='string'),restore_references=dict(type='boolean',default=False,description='Opt in to restore missing Modbus status, poll and command bindings from existing IDs on the temporary copy.'))
        if i:props.update(steps=dict(type='array',items=dict(type='object')),watch=dict(type='array',items=dict(type='string')),period_ms=dict(type='integer',default=10))
        desc=('Step the installed Owen Logic simulation engine (3.3.379.0 or 3.4.381.0) on a copy. Digital I1 etc. boolean inputs. Watch unique variable names or GUIDs. Optional output_dir saves catalog. No external polling.' if i else 'Compile a trusted local PR103 .owle copy via installed Owen Logic (3.3.379.0 or 3.4.381.0) and its shipped builder into default.prg in a new output subfolder. owen reports the loaded runtime, project_versions reports source metadata. No upload or hardware verification.')
        m.TOOLS.append(dict(name=name,description=desc,inputSchema=dict(type='object',properties=props,required=['path','steps','watch'] if i else ['path','output_dir'],additionalProperties=False)))
    import copy
    compare_tool=copy.deepcopy(m.TOOLS[-1])
    key='owen_logic_pr103_compare'
    compare_tool.update(name=key,description='Compare installed Owen simulation and experimental graph cycle by cycle on the same trusted copy. Check match and mismatch_counts. No hardware.')
    del compare_tool['inputSchema']['properties']['restore_references']
    m.TOOLS.append(compare_tool)
    old=m.call_tool
    def dispatch(name,arguments):
        if name==key:return m.tool_result(compare(arguments))
        if name in names:return m.tool_result(execute(arguments,name==names[1]))
        return old(name,arguments)
    m.call_tool=dispatch
    status=m.capability_status
    def capabilities():
        r=status()
        r['pr103_extension']+=names+[key]
        r['implemented_scope']['pr103_extension'].append('Native PR103 .prg build and OEM simulation on isolated desktop via installed DLLs. No hardware verification or upload.')
        return r
    m.capability_status=capabilities
    m.SERVER_VERSION='0.73.67+pr103.4'
