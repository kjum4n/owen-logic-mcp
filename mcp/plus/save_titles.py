"""OWEN Logic 3.4 reads title font information even for untitled ST instances."""
from copy import deepcopy
import json

BLOCKS = {41: 'ElementBlockStoreModel', 37: 'ElementBlockModel'}


def title_slots(documents, *, repair=False):
    """Check all diagrams without touching code, ports or the instance label."""
    pending = []
    issues = []
    for doc in documents.values():
        model = doc.get('DocumentModel') if isinstance(doc, dict) else None
        if not isinstance(model, dict):
            continue
        for element in model.get('Elements') or ():
            key = BLOCKS.get(element.get('Discriminator'))
            if not key:
                continue
            block = element.get(key) or {}
            item = block.get('ElementModel') or {}
            parts = item.get('Primitives') or []
            names = {p.get('Name'): p for p in parts if isinstance(p, dict)}
            if 'textTitle' in names or 'TextPrimitive' in names:
                continue
            label = names.get('textIdentificator') or {}
            style = label.get('TextStyleModel')
            if (not isinstance(parts, list) or label.get('Discriminator') != 2 or
                    not isinstance(style, dict) or not style.get('FontName') or
                    not isinstance(style.get('FontSize'), (int, float)) or style['FontSize'] <= 0):
                issues.append(str(item.get('UniqueId', 'unknown')))
            else:
                pending.append((parts, label))
    if repair:
        if issues:
            raise ValueError('Missing title and no usable textIdentificator style: ' + ', '.join(issues[:10]))
        for parts, label in pending:
            title = deepcopy(label)
            title.pop('UniqueId', None)
            title.update(Name='textTitle', Text='')
            parts.append(title)
    return dict(missing=len(pending)+len(issues), repaired=len(pending) if repair else 0,
                unresolved=issues)


def repair_bytes(raw):
    documents = json.loads(raw)
    report = title_slots(documents, repair=True)
    if report['repaired']:
        raw = json.dumps(documents, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return raw
