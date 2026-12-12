def restore(d):
    refs=d['ExternalVariableReferences']
    ids={v['VariableModel']['UniqueId'] for v in d['DocumentModel']['Variables'] if 'VariableModel' in v}
    added=[]
    def add(k,uid,binding,action,num):
        if not binding or binding=='00000000-0000-0000-0000-000000000000':return
        if binding not in ids:raise ValueError('Missing variable '+binding)
        for x in refs:
            if x.get(k)==uid and x['ReferenceAction']==action:
                if x['BindingVariableUniqueId']!=binding:raise ValueError('Conflicting reference')
                return
        x={k:uid,'ReferenceAction':action,'BindingVariableUniqueId':binding,'Discriminator':num}
        refs.append(x)
        added.append(x)
    for dev in d['ProjectSettingModels']:
        if 'StatusVariableUId' not in dev:continue
        for key,a in [('StatusVariableUId',2),('PollVariableUId',1)]:
            add('SlaveDeviceModelUId',dev['UniqueId'],dev.get(key),a,3)
        for v in dev['VariableModels']:
            add('RemoteVariableModelUId',v['UniqueId'],v.get('VariableAsCommandUId'),1,2)
    return added
