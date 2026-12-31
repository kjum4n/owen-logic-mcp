import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'plus'))
import owen_logic_server as server
import extension
from save_titles import repair_bytes, title_slots


def diagram(kind=41):
    key = 'ElementBlockStoreModel' if kind == 41 else 'ElementBlockModel'
    label = dict(Name='textIdentificator', Text='Drive1', Discriminator=2, X=7, Y=8,
                 Width=77, Height=8, TextStyleModel=dict(FontName='Consolas', FontSize=8))
    model = dict(UniqueId='drive', Title='Drive', Ports=[dict(UniqueId='in')], Primitives=[label])
    return dict(DocumentModel=dict(Elements=[{'Discriminator':kind, key:dict(ElementModel=model)}]))


class SaveTitleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / 'input.owle'
        self.docs = {'main': diagram(), 'nested': diagram(37)}
        self.entries = [dict(name='Project', data=json.dumps(self.docs).encode()),
                        dict(name='StFunctionBlocks', data=b'[]'),
                        dict(name='Other', data=b'unchanged')]
        with zipfile.ZipFile(self.file, 'w') as z:
            for entry in self.entries:
                z.writestr(entry['name'], entry['data'])

    def test_check_and_copy(self):
        original = self.file.read_bytes()
        args = dict(path=str(self.file))
        self.assertEqual(extension.check_titles(args)['missing'], 2)
        self.assertEqual(list(self.root.iterdir()), [self.file])
        result = extension.check_titles(dict(args, output_dir=str(self.root)))
        self.assertEqual(result['repaired'], 2)
        self.assertEqual(original, self.file.read_bytes())
        with zipfile.ZipFile(result['copy']) as z:
            self.assertEqual(z.read('StFunctionBlocks'), b'[]')
            self.assertEqual(z.read('Other'), b'unchanged')
            raw = z.read('Project')
            self.assertEqual(repair_bytes(raw), raw)
            docs = json.loads(raw)
        for doc, key in [('main','ElementBlockStoreModel'), ('nested','ElementBlockModel')]:
            parts = docs[doc]['DocumentModel']['Elements'][0][key]['ElementModel']['Primitives']
            title = parts.pop()
            self.assertEqual(title, dict(parts[0], Name='textTitle', Text=''))
        self.assertEqual(docs, self.docs)

    def test_existing_labels_and_other_blocks_unchanged(self):
        for name in ['textTitle', 'TextPrimitive']:
            docs = {'main': diagram()}
            parts = docs['main']['DocumentModel']['Elements'][0]['ElementBlockStoreModel']['ElementModel']['Primitives']
            parts.append(dict(parts[0], Name=name, Text='Visible'))
            docs['other'] = diagram(10)
            before = copy.deepcopy(docs)
            self.assertEqual(title_slots(docs, repair=True)['missing'], 0)
            self.assertEqual(docs, before)

    def test_incomplete_style_rejected_before_mutating(self):
        self.docs['nested']['DocumentModel']['Elements'][0]['ElementBlockModel']['ElementModel']['Primitives'].clear()
        before = copy.deepcopy(self.docs)
        with self.assertRaisesRegex(ValueError,'drive'):
            title_slots(self.docs, repair=True)
        self.assertEqual(before, self.docs)

    def test_project_and_st_section_writers(self):
        for key, value in [('Project', self.docs), ('StFunctionBlocks', [{'SourceCode':'sample'}])]:
            server.write_owle_json_section(self.file, self.entries, key, value)
            with zipfile.ZipFile(self.file) as z:
                self.assertEqual(title_slots(json.loads(z.read('Project')))['missing'], 0)
                self.assertEqual(z.read('Other'), b'unchanged')
                if key == 'StFunctionBlocks':
                    self.assertEqual(json.loads(z.read(key)), value)

    def test_import_st_definition(self):
        block = self.root / 'block.fbst'
        with zipfile.ZipFile(block, 'w') as z:
            z.writestr('Template', json.dumps([dict(Name='Demo',Id='one')]))
            z.writestr('MetaData', json.dumps(dict(MetaData=dict(FunctionBlockUniqueId='one'))))
        result = extension.merge(dict(project=str(self.file),path=str(block),output_dir=str(self.root)))
        self.assertEqual(extension.check_titles(result)['missing'], 0)
        self.assertEqual(extension.check_titles(dict(path=str(self.file)))['missing'], 2)
