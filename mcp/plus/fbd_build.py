"""Native OWEN FBD macro generator. Explicit pins, no ST, no feedback wires."""
import json, uuid, re
from pathlib import Path
from excel_to_fbd import Diagram, model_of, write_archive, text_primitive
from verify_fbd import validate_structure
from save_titles import title_slots
from extension import native, folder, need, package

# FbType, serialized discriminator, native input order
OPS={'TON':(17,12,'I'),'TOF':(18,10,'I'),'TP':(31,11,'I'),
     'CT':(19,25,'C'),'CTU':(42,26,'CR'),'RS':(27,15,'RS'),'SR':(28,16,'SR'),
     'RTRIG':(15,13,'I'),'FTRIG':(16,14,'I'),
     'AND':(5,18,'AB'),'OR':(4,18,'AB'),'XOR':(6,18,'AB'),'NOT':(14,18,'I')}
NS=uuid.UUID('9b959950-c08e-4729-b62b-e35b0ac900b3')

def ident(n):
    need(isinstance(n,str) and re.fullmatch(r'[^\W\d]\w{0,23}',n) and not re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])',n),'Invalid name '+str(n)[:40])
    return n

def generate(a):
    name=ident(a['name'])
    inputs=a['inputs']
    outputs=a['outputs']
    blocks=a['blocks']
    need(isinstance(inputs,list) and 1<=len(inputs)<=32 and isinstance(outputs,dict) and 1<=len(outputs)<=32 and 1<=len(blocks)<=128,'Expected 1..32 inputs/outputs, 1..128 blocks')
    names=[ident(n) for n in inputs+list(outputs)+[b['id'] for b in blocks]]
    need(len(names)==len(set(n.casefold() for n in names)),'Duplicate name or feedback')
    d=Diagram(name,NS,'FBD',outputs=[(n,0) for n in outputs])
    pins={};levels={};counts={};used=set();positions={}
    for i,n in enumerate(inputs):
        e,_,o=d.block(n,12,38,[],[0],0,55*i,width=88,extra=dict(Index=i,InputName=n))
        d.inputs.append(e)
        pins[n]=o[0];levels[n]=0
    for b in blocks:
        n=b['id']
        op=b['type']
        args=b['in']
        if op=='LATCH':
            need(set(args)=={'start','stop'},'LATCH requires start and stop')
            op='RS'
            args={'R':args['stop'],'S':args['start']}
        need(op in OPS,'Unsupported block '+op)
        fb,k,labels=OPS[op]
        need(isinstance(args,dict) and set(args)==set(labels),op+' requires '+labels)
        sources=[args[c] for c in labels]
        need(all(s in pins for s in sources),n+' references unknown signal, forward reference or feedback')
        used.update(sources)
        level=1+max(levels[s] for s in sources)
        x=level*150
        y=positions.get(level,0)
        positions[level]=y+60
        counts[op]=idx=counts.get(op,0)+1
        fields={'id','type','in'}
        extra={}
        param=None
        if op in ('TON','TOF','TP'):
            ms=b.get('ms')
            need(type(ms)==int and 1<=ms<=3600000,'ms must be 1..3600000')
            fields.add('ms')
            extra=dict(ImpulseTime=ms/1000,TimeScale=0)
            param=('textPrimitiveT',str(ms/1000).rstrip('0').rstrip('.')+'с')
        elif op in ('CT','CTU'):
            pv=b.get('count')
            need(type(pv)==int and 1<=pv<=65535,'count must be 1..65535')
            fields.add('count')
            extra=dict(FinalValue=pv)
            if op=='CT':extra['IsUseRetain']=False
            param=('textPrimitiveN',str(pv))
        need(set(b)==fields,'Unexpected fields in '+n)
        if k==18:extra=dict(FbType=fb,PinDefaultValue=int(op=='AND'))
        e,ins,out=d.block(op,fb,k,[0]*len(labels),[0],x,y,width=86,extra=extra,comment=n,labels=k!=18)
        m=model_of(e)
        if k!=18:
            e['ElementBlockModel']=dict(ElementModel=e.pop('ElementModel'),Identificator=idx)
            prim=m['Primitives']
            prim[1]['Text']=op+str(idx)
            for j,label in enumerate(labels):
                prim.append(text_primitive(label,x+6,y+5+12*j,18,name='TextPrimitive' if not j else 'TextPrimitive_2'))
            prim.append(text_primitive('Q',x+69,y+5,16,name='TextPrimitive_3'))
            if param:prim.append(dict(TextModel=text_primitive(param[1],x+24,y+12,44,name=param[0]),Discriminator=5))
        for s,t in zip(sources,ins):d.wire(pins[s],t)
        pins[n]=out[0];levels[n]=level
    for i,(n,s) in enumerate(outputs.items()):
        need(s in pins,'Unknown output source '+str(s))
        used.add(s)
        d.output(n,0,pins[s],150*(max(levels.values())+1),i*60)
    need(set(pins)==used,'Unused signals '+str(sorted(set(pins)-used)))
    d.finish()
    meta=d.store['MetaData']
    meta['ComponentMetaData']['GroupName']='FBD'
    meta['MetaDataInputs']=[dict(Name=s,DataType=0,Description=s) for s in inputs]
    validate_structure({d.uid:d.store})
    return d

def execute(a):
    if 'path' in a:
        p=Path(a['path'])
        need(p.is_absolute() and p.suffix.lower()=='.json' and p.stat().st_size<=256000,'Expected absolute .json path under 256 KB')
        spec=json.loads(p.read_text(encoding='utf-8-sig'))
        need(not set(a).intersection(('name','inputs','outputs','blocks')),'Choose path or inline specification')
    else:spec={k:a[k] for k in ('name','inputs','outputs','blocks')}
    need(set(spec)=={'name','inputs','outputs','blocks'},'Invalid FBD specification')
    d=generate(spec)
    dest=folder(a)
    f=dest/(d.name+'.tple')
    write_archive(f,d,{d.uid:d.store})
    docs,uid=package(f)
    validate_structure(docs)
    need(docs[uid]==d.store,'Archive roundtrip failed')
    result=dict(macro=str(f),spec=str(dest/'fbd.json'),blocks=len(spec['blocks']),compiled=False,hardware=False)
    if a.get('native_check',True):result['native']=native(dict(path=str(f)))
    (dest/'fbd.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf8')
    (dest/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    return result

def test_macro(a):
    import zipfile,tempfile
    from extension import checkzip
    from pr103_native import native as runtime
    from excel_to_fbd import text_primitive
    spec=json.loads(Path(a['spec']).read_text(encoding='utf-8-sig'))
    child=generate(spec)
    ni,no=len(spec['inputs']),len(spec['outputs'])
    need(ni<=6 and no<=10,'Test fixture supports I1..I6 and Q1..Q10')
    path=Path(a['project'])
    need(path.is_absolute() and path.suffix.lower()=='.owle' and path.stat().st_size<64000000,'Expected a trusted local PR103 .owle')
    with zipfile.ZipFile(path) as z:
        checkzip(z)
        original={n:z.read(n) for n in z.namelist()}
    docs=json.loads(original['Project'])
    roots=[v for v in docs.values() if v['DocumentModel']['DevValue'].startswith('ПР103')]
    need(len(roots)==1 and not any(v.get('Password') for v in docs.values()),'Expected one unprotected PR103')
    need(child.uid not in docs,'Macro is already present. Choose a unique name')
    m=roots[0]['DocumentModel']
    d=Diagram('Test',uuid.uuid4(),'')
    pins={}
    for el in m['Elements']:
        if el['Discriminator'] not in (2,3):continue
        mm=model_of(el)
        port=mm['Ports'][0]
        title=mm['Title']
        if not re.fullmatch('[IQ][0-9]+',title):continue
        need(title not in pins and port['DataType']==0,'Invalid digital port '+title)
        p=pins[title]=port['UniqueId']
        l=mm['Location']
        d.locations[p]=(l['X']+20 if el['Discriminator']==2 else l['X'],l['Y']+5)
        d.types[p]=0
    imap={n:'I'+str(i+1) for i,n in enumerate(spec['inputs'])}
    omap={n:'Q'+str(i+1) for i,n in enumerate(spec['outputs'])}
    need(set(imap.values())|set(omap.values())<=set(pins),'Required I/Q pins not found')
    targets={pins[q] for q in omap.values()}
    m['ConnectorModels']=[c for c in m['ConnectorModels'] if c['ConnectorModel']['ToPortUId'] not in targets]
    ids=lambda elements:[model_of(e)['UniqueId'] for e in elements]
    e,ins,outs=d.block(child.name,-1,37,[0]*ni,[0]*no,850,45,width=200,labels=True,in_owners=ids(child.inputs),out_owners=ids(child.outputs))
    b=e.pop('ElementModel')
    for i,(n,pin) in enumerate(imap.items()):
        b['Primitives'].append(text_primitive(n,854,50+12*i,70,name='TextPrimitive' if not i else 'InputLabel'+str(i)))
        d.wire(pins[pin],ins[i])
    for i,(n,pin) in enumerate(omap.items()):
        b['Primitives'].append(text_primitive(n,940,50+12*i,100,name='OutputLabel'+str(i)))
        d.wire(outs[i],pins[pin])
    e.update(ElementBlockModel=dict(ElementModel=b,Identificator=1),MacroUniqueId=child.uid,LastUpdatingId=child.modification,Properties=dict(UniquePropertyNames=[],PropertyItemModels=[]))
    m['Elements'].append(e)
    m['ConnectorModels'].extend(d.wires)
    docs[child.uid]=child.store
    cases=a['steps']
    need(1<=len(cases)<=200,'1..200 steps')
    steps=[]
    for c in cases:
        need(set(c['inputs'])==set(imap) and all(type(v)==bool for v in c['inputs'].values()),'All inputs must be boolean')
        exp=c.get('expected',{})
        need(set(exp)<=set(omap) and all(type(v)==bool for v in exp.values()),'Unknown output or non-boolean expectation')
        steps.append({imap[k]:v for k,v in c['inputs'].items()})
    with tempfile.TemporaryDirectory(prefix='owen_fixture_') as tmp:
        fixture=Path(tmp)/'test.owle'
        with zipfile.ZipFile(fixture,'w',zipfile.ZIP_DEFLATED) as z:
            for n,data in original.items():z.writestr(n,json.dumps(docs,ensure_ascii=False).encode() if n=='Project' else data)
        result=runtime.execute(dict(path=str(fixture),steps=steps,watch=list(omap.values()),period_ms=a.get('period_ms',100)),True)
    if not result.get('ok'):return result
    failures=[];trace=[];checks=0
    for case,row in zip(cases,result['trace'],strict=True):
        actual={n:bool(row['values'][pin]) for n,pin in omap.items()}
        trace.append(dict(ms=row['ms'],values=actual))
        for n,x in case.get('expected',{}).items():
            checks+=1
            if actual[n]!=x:failures.append(dict(ms=row['ms'],output=n,expected=x,actual=actual[n]))
    dest=folder(a)
    report=dict(ok=not failures,checks=checks,cycles=len(trace),failures=failures,inputs=imap,outputs=omap,hardware=False,report=str(dest/'test.json'))
    (dest/'test.json').write_text(json.dumps(dict(report,trace=trace,steps=cases),indent=2,ensure_ascii=False),encoding='utf8')
    return report

def edit(a):
    """List native blocks or edit a batch on a fresh, isolated copy."""
    import zipfile
    from extension import checkzip
    path=Path(a['path'])
    part={'.owle':'Project','.tple':'Template'}.get(path.suffix.lower())
    need(path.is_absolute() and part and path.stat().st_size<=64000000,'Expected local OWLE or TPLE')
    with zipfile.ZipFile(path) as z:
        checkzip(z)
        files={k:z.read(k) for k in z.namelist()}
    docs=json.loads(files[part])
    need(not any(d.get('Password') or d.get('MetaData',{}).get('HasPassword') for d in docs.values()),'Protected document')
    types={(fb,k):op for op,(fb,k,_) in OPS.items() if k!=18}
    index={}
    for uid,d in docs.items():
        for e in d['DocumentModel']['Elements']:
            m=e.get('ElementBlockModel',{}).get('ElementModel',{})
            op=types.get((m.get('FbType'),e['Discriminator']))
            if not op:continue
            key=(uid,m['UniqueId'])
            need(key not in index,'Ambiguous block ID')
            index[key]=(e,m,op)
    def describe(key):
        e,m,op=index[key]
        return dict(document=key[0],id=key[1],type=op,comment=m.get('Comment'),number=e['ElementBlockModel']['Identificator'],
                    count=e.get('FinalValue'),time=e.get('ImpulseTime'),scale=e.get('TimeScale'))
    edits=a.get('edits',[])
    if not edits:return dict(blocks=[describe(k) for k in index])
    changed=set()
    touched=set()
    for item in edits:
        key=(item['document'],item['id'])
        need(key in index and key not in touched,'Unknown or repeated element')
        e,m,op=index[key]
        need(item['expected_type']==op,'Type has changed')
        uid=key[0]
        doc=docs[uid]['DocumentModel']
        def label(name,value):
            found=[p.get('TextModel',p) for p in m['Primitives'] if p.get('TextModel',p).get('Name')==name]
            need(len(found)==1,'Unsupported label '+name)
            found[0]['Text']=value
        arg='ms' if op in ('TON','TOF','TP') else 'count' if op in ('CT','CTU') else 'new_type'
        need(set(item)=={'id','document','expected_type',arg},'Expected '+arg)
        v=item[arg]
        if arg=='ms':
            need(type(v)==int and 1<=v<=3600000,'Time must be 1..3600000 ms')
            e.update(ImpulseTime=v/1000,TimeScale=0)
            label('textPrimitiveT',str(v/1000).rstrip('0').rstrip('.')+'с')
        elif arg=='count':
            need(type(v)==int and 1<=v<=65535,'Count must be 1..65535')
            e['FinalValue']=v
            label('textPrimitiveN',str(v))
        else:
            need((op,v) in [('RS','SR'),('SR','RS'),('RTRIG','FTRIG'),('FTRIG','RTRIG')],'Only RS/SR or RTRIG/FTRIG')
            fb,k,pins=OPS[v]
            if v in ('RS','SR'):
                ports=[p['UniqueId'] for p in m['Ports'] if p['PortType']==0]
                wires={c['ConnectorModel']['ToPortUId']:c['ConnectorModel'] for c in doc['ConnectorModels']}
                need(len(ports)==2 and all(p in wires for p in ports),'Both S and R must be wired')
                x,y=[wires[p] for p in ports]
                need(len(x['Points'])>=2 and len(y['Points'])>=2,'Unsupported wire')
                x['ToPortUId'],y['ToPortUId']=ports[::-1]
                x['Points'][-1],y['Points'][-1]=y['Points'][-1],x['Points'][-1]
                label('TextPrimitive',pins[0])
                label('TextPrimitive_2',pins[1])
            num=1+max([0]+[q['ElementBlockModel']['Identificator'] for q in doc['Elements'] if q['Discriminator']==k])
            e['ElementBlockModel']['Identificator']=num
            e['Discriminator']=k
            m.update(Title=v,FbType=fb)
            label('textIdentificator',v+str(num))
            index[key]=(e,m,v)
        changed.add(uid)
        touched.add(key)
    versions={}
    while changed:
        uid=changed.pop()
        d=docs[uid]
        if d['DocumentModel']['DevValue']!='Macro' or uid in versions:continue
        version=versions[uid]=str(uuid.uuid4())
        d['LastUpdatingId']=version
        d['MetaData']['ComponentMetaData']['ModificationId']=version
        for parent,container in docs.items():
            for instance in container['DocumentModel']['Elements']:
                if instance.get('MacroUniqueId')==uid:
                    instance['LastUpdatingId']=version
                    changed.add(parent)
    title_slots(docs,repair=True)
    files[part]=json.dumps(docs,ensure_ascii=False).encode()
    if part=='Template':
        meta=json.loads(files['MetaData'])
        root=meta['ComponentMetaData']['UniqueId']
        meta['ComponentMetaData']['ModificationId']=versions[root]
        files['MetaData']=json.dumps(meta,ensure_ascii=False).encode()
    dest=folder(a)/path.name
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
        for n,data in files.items():z.writestr(n,data)
    with zipfile.ZipFile(dest) as z:
        need(z.testzip() is None and json.loads(z.read(part))==docs,'Archive validation failed')
    return dict(copy=str(dest),changed=[describe(k) for k in sorted(touched)],compiled=False,
                native=native(dict(path=str(dest))) if part=='Template' else None)



def install(m):
    key='owen_logic_fbd_build'
    old=m.call_tool
    status=m.capability_status
    s=dict(type='string')
    mapping=dict(type='object',additionalProperties=s)
    block=dict(type='object',required=['id','type','in'],additionalProperties=False,properties={'id':s,'type':dict(type='string',enum=list(OPS)+['LATCH']),'in':mapping,'ms':dict(type='integer'),'count':dict(type='integer')})
    props=dict(name=s,inputs=dict(type='array',items=s),blocks=dict(type='array',items=block),outputs=mapping,path=s,output_dir=s,native_check=dict(type='boolean',default=True))
    desc='Create editable OWEN FBD .tple macro without ST. Give absolute output_dir and either path to fbd.json or name, inputs (BOOL names), ordered blocks and outputs {coil:signal}. Each block has id, type and in mapping pins to inputs or preceding ids. TON/TOF/TP use I and ms, CT uses C and count, CTU uses C,R and count, RTRIG/FTRIG/NOT use I, RS/SR use S,R, LATCH uses start,stop (RS reset priority), AND/OR/XOR use A,B. Native macro load check by default. Test stateful blocks via native_sim on a project copy.'
    m.TOOLS.append(dict(name=key,description=desc,inputSchema=dict(type='object',properties=props,required=['output_dir'],additionalProperties=False)))
    testkey='owen_logic_fbd_test'
    signals=dict(type='object',additionalProperties=dict(type='boolean'))
    cases=dict(type='array',items=dict(type='object',properties=dict(inputs=signals,expected=signals),required=['inputs'],additionalProperties=False))
    testprops=dict(spec=s,project=s,output_dir=s,steps=cases,period_ms=dict(type='integer',default=100))
    m.TOOLS.append(dict(name=testkey,description='Simulate fbd.json via OWEN on a disposable copy of a trusted PR103 project. Maps named inputs and outputs by order to I1..I6 and Q1..Q10, replacing those output connections only inside the temporary simulation. All paths absolute. Supply all BOOL inputs per step and optional expected outputs. No upload. Use checks and failures.',inputSchema=dict(type='object',properties=testprops,required=['spec','project','output_dir','steps'],additionalProperties=False)))
    editkey='owen_logic_fbd_edit'
    props=dict(document=s,id=s,expected_type=s,ms=dict(type='integer'),count=dict(type='integer'),new_type=s)
    edits=dict(type='array',items=dict(type='object',properties=props,required=['document','id','expected_type'],additionalProperties=False))
    m.TOOLS.append(dict(name=editkey,description='List existing FBD blocks in OWLE/TPLE by absolute path. With edits and absolute output_dir create a new copy. Set ms for TON/TOF/TP, count for CT/CTU, new_type for RTRIG/FTRIG or RS/SR (preserves S/R signals). Editing a macro definition affects all its instances. No upload.',inputSchema=dict(type='object',properties=dict(path=s,output_dir=s,edits=edits),required=['path'],additionalProperties=False)))
    def dispatch(name,args):
        if name==editkey:return m.tool_result(edit(args))
        if name==testkey:return m.tool_result(test_macro(args))
        if name==key:return m.tool_result(execute(args))
        return old(name,args)
    def caps():
        r=status()
        r['pr103_extension'].extend([key,testkey,editkey])
        r['implemented_scope']['pr103_extension'].append(desc)
        return r
    m.call_tool=dispatch
    m.capability_status=caps
    m.SERVER_VERSION='0.73.67+pr103.14'
