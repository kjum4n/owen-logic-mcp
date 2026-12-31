"""Offline regression tests for PR103 native version reporting and local PowerShell discovery.

No native Owen process, Modbus socket, serial port, or physical relay is used.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

MCP=Path(__file__).resolve().parent
sys.path.insert(0,str(MCP/'plus'))
import extension
from pr103_native import native

class NativeVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/'synthetic.owle'
        self.out=self.root/'out'
        with zipfile.ZipFile(self.source,'w') as archive:
            archive.writestr('Project',json.dumps({'synthetic':{'DocumentModel':{'DevValue':'\u041f\u0420103'}}}))
        self.hash=hashlib.sha256(self.source.read_bytes()).hexdigest()

    def fake_launcher(self,lines,code=0,sim=False):
        def launch(args,timeout):
            target=Path(args[2])
            log=target.parent/(target.name+'.log')
            log.write_text('\n'.join(lines)+'\n',encoding='utf-8')
            if sim:
                target.write_text(json.dumps({'trace':[{'ms':10,'values':{'Q1':True}}],'variables':1}),encoding='utf-8')
            else:
                target.write_bytes(b'SYNTHETIC_TEST_ONLY')
            return code
        return launch

    def build(self,lines,code=0):
        with patch.object(native,'launch',self.fake_launcher(lines,code)):
            result=native.execute({'path':str(self.source),'output_dir':str(self.out)},False)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),self.hash)
        self.assertFalse(result['hardware_verified'])
        return result

    def test_project_metadata_is_not_the_builder_version(self):
        model=dict(DevValue='ПР103',ApplicationVersionCreated='2.11.370.0',
                   LastChangingApplicationVersion='3.3.379.0')
        with zipfile.ZipFile(self.source,'w') as archive:
            archive.writestr('Project',json.dumps({'synthetic':{'DocumentModel':model}}))
        self.hash=hashlib.sha256(self.source.read_bytes()).hexdigest()
        result=self.build(self.success_lines('3.4.381.0'))
        self.assertTrue(result['ok'])
        self.assertEqual(result['owen'],'3.4.381.0')
        self.assertEqual(result['project_versions'],dict(created='2.11.370.0',last_saved='3.3.379.0'))
        self.assertTrue(result['last_saved_differs_from_owen'])
        self.assertFalse(self.build(self.success_lines('3.3.379.0'))['last_saved_differs_from_owen'])

    def test_no_project_version_or_conflicting_builder(self):
        result=self.build(self.success_lines('3.4.381.0'))
        self.assertIsNone(result['last_saved_differs_from_owen'])
        conflict=self.build(['owen_version 3.3.379.0']+self.success_lines('3.4.381.0'))
        self.assertFalse(conflict['ok'])
        self.assertIsNone(conflict['owen'])

    def success_lines(self,version):
        return ['owen_version '+version,'offline','compiled','memory {"RamSizeUsed":1}']

    def test_build_reports_both_supported_versions(self):
        for version in ('3.3.379.0','3.4.381.0'):
            with self.subTest(version=version):
                result=self.build(self.success_lines(version))
                self.assertTrue(result['ok'])
                self.assertEqual(result['owen'],version)
                self.assertTrue(result['unchanged'])
                self.assertEqual(json.loads((Path(result['artifacts'])/'report.json').read_text(encoding='utf-8'))['owen'],version)

    def test_explicit_unsupported_exit(self):
        result=self.build(['owen_version 9.0.0.0'],5)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'],'Unsupported Owen Logic version')
        self.assertEqual(result['owen'],'9.0.0.0')
        self.assertFalse(self.out.exists())

    def test_unsupported_version_even_with_success_exit(self):
        result=self.build(self.success_lines('9.0.0.0'))
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'],'Unsupported Owen Logic version')
        self.assertFalse(self.out.exists())

    def test_missing_version_cannot_succeed(self):
        result=self.build(self.success_lines('3.4.381.0')[1:])
        self.assertFalse(result['ok'])
        self.assertIsNone(result['owen'])
        self.assertFalse(self.out.exists())

    def test_conflicting_versions_cannot_succeed(self):
        result=self.build(self.success_lines('3.4.381.0')+['owen_version 3.3.379.0'])
        self.assertFalse(result['ok'])
        self.assertIsNone(result['owen'])
        self.assertFalse(self.out.exists())

    def test_missing_offline_guard_cannot_succeed(self):
        result=self.build([x for x in self.success_lines('3.4.381.0') if x!='offline'])
        self.assertFalse(result['ok'])
        self.assertFalse(self.out.exists())

    def test_sim_reports_supported_version_and_trace(self):
        with patch.object(native,'launch',self.fake_launcher(['owen_version 3.4.381.0','offline'],sim=True)):
            result=native.execute({'path':str(self.source),'steps':[{'I1':True}],'watch':['Q1']},True)
        self.assertTrue(result['ok'])
        self.assertEqual(result['owen'],'3.4.381.0')
        self.assertEqual(result['trace'],[{'ms':10,'values':{'Q1':True}}])
        self.assertFalse(result['hardware_verified'])

    def test_protected_project_rejected_before_launch(self):
        with zipfile.ZipFile(self.source,'w') as archive:
            archive.writestr('Project',json.dumps({'synthetic':{'Password':'synthetic lock','DocumentModel':{'DevValue':'\u041f\u0420103'}}}))
        with patch.object(native,'launch') as launch:
            with self.assertRaisesRegex(ValueError,'unprotected PR103'):
                native.execute({'path':str(self.source),'output_dir':str(self.out)},False)
        launch.assert_not_called()

class PowerShellDiscoveryTests(unittest.TestCase):
    def test_missing_config_falls_back_to_path(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(extension,'BASE',Path(tmp)), patch.object(extension.shutil,'which',return_value='PATH_RESULT'):
            self.assertEqual(extension.powershell_executable(),'PATH_RESULT')

    def test_valid_local_override(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(extension,'BASE',Path(tmp)), patch.object(extension.shutil,'which',return_value='PATH_RESULT'):
            root=Path(tmp)
            exe=root/'pwsh.exe'
            exe.touch()
            (root/'pwsh.path').write_text(str(exe),encoding='utf-8-sig')
            self.assertEqual(extension.powershell_executable(),str(exe))

    def test_invalid_local_override_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(extension,'BASE',Path(tmp)), patch.object(extension.shutil,'which',return_value='PATH_RESULT'):
            root=Path(tmp)
            (root/'other.exe').touch()
            (root/'pwsh.path').write_text(str(root/'other.exe'),encoding='utf-8')
            self.assertEqual(extension.powershell_executable(),'PATH_RESULT')

    def test_standard_install_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(extension,'BASE',Path(tmp)), patch.object(extension.shutil,'which',return_value=None), patch.dict(os.environ,{'ProgramFiles':tmp}):
            exe=Path(tmp)/'PowerShell/7/pwsh.exe'
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.assertEqual(extension.powershell_executable(),str(exe))

class StdioSurfaceTests(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        requests=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},{'jsonrpc':'2.0','id':2,'method':'tools/list'}]
        result=subprocess.run([sys.executable,str(MCP/'owen_logic_server.py')],input=''.join(json.dumps(x)+'\n' for x in requests),capture_output=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        init,tools=map(json.loads,result.stdout.splitlines())
        self.assertEqual(init['result']['serverInfo']['version'],'0.73.67+pr103.13')
        by_name={t['name']:t for t in tools['result']['tools']}
        for name in ('owen_logic_pr103_native_build','owen_logic_pr103_native_sim'):
            self.assertIn('3.4.381.0',by_name[name]['description'])
        self.assertIn('Expected old value'.lower(),by_name['owen_logic_pr103_write_one']['description'].lower())
        self.assertNotIn('owen_logic_pr103_set_bench_ip',by_name)
        self.assertNotIn('owen_logic_pr103_info',by_name)

if __name__=='__main__':
    unittest.main()
