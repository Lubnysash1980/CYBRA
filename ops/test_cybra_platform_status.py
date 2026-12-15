import importlib.util
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('platform_status', Path(__file__).with_name('cybra-platform-status.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class TestStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = Path(self.tmp.name)
        self.h, self.l = 'a'*40, 'b'*40
        (self.s/'board-target').write_text('/hub\n'+self.h+'\n')
        (self.s/'ledger-target').write_text('/ledger\n'+self.l+'\n')
    def write(self,p,d):
        p.mkdir(parents=True)
        for n,v in d.items(): (p/n).write_bytes(v)
        sums=''.join(m.digest(v)+'  '+n+'\n' for n,v in d.items()).encode()
        (p/'SHA256SUMS').write_bytes(sums)
        return sums
    def fixture(self, failed=False, checkpoint=True):
        r=self.s/'run.test'
        man=f'commit={self.h}\nledger_commit={self.l}\nexit_code={int(failed)}\nhub_exit={int(failed)}\nledger_exit=0\nledger_status=OFFLINE_PASS\nboard_exit=0\nboard_status=LOCAL_GATE_PASS\nproduction_ready=false\nboard_published=false\ngolden_smart_dump=NOT_PROMOTED\n'.encode()
        sums=self.write(r,{'test.log':b'test','ledger.log':b'ledger','board.log':b'board','manifest':man})
        if checkpoint:
            d={n:b'fixture' for n in m.BASE|m.PATCH}
            d.update({'actions.manifest':man,'actions.SHA256SUMS':sums,'targets.json':json.dumps({'hub':['/hub',self.h],'ledger':['/ledger',self.l],'source_only':True,'production_ready':False}).encode()})
            d=dict(sorted(d.items()))
            ss=''.join(m.digest(v)+'  '+n+'\n' for n,v in d.items()).encode()
            self.write(self.s/'autostake'/('stake.'+m.digest(ss)),d)
        return r
    def test_no_run(self): self.assertEqual(m.status(self.s)['status'],'NOT_AVAILABLE')
    def test_pass(self):
        self.fixture(); x=m.status(self.s); self.assertEqual(x['status'],'LOCAL_PASS'); self.assertFalse(x['production_ready']); self.assertFalse(x['board_published'])
    def test_failed_lane(self): self.fixture(failed=True); self.assertEqual(m.status(self.s)['status'],'INCOMPLETE')
    def test_no_checkpoint(self): self.fixture(checkpoint=False); self.assertEqual(m.status(self.s)['status'],'INCOMPLETE')
    def test_tamper(self): (self.fixture()/'test.log').write_text('bad'); self.assertEqual(m.status(self.s)['status'],'INVALID_EVIDENCE')
    def test_revision(self): self.fixture(); (self.s/'board-target').write_text('/hub\n'+'c'*40+'\n'); self.assertEqual(m.status(self.s)['status'],'STALE_REVISION')
    def test_pending(self): self.fixture(); (self.s/'hub-activation.pending').touch(); self.assertEqual(m.status(self.s)['status'],'ACTIVATION_PENDING')
    def test_old(self): p=self.fixture()/'SHA256SUMS'; os.utime(p,(time.time()-1900,)*2); self.assertEqual(m.status(self.s)['status'],'STALE_RUN')
    def test_tampered_checkpoint(self): self.fixture(); p=next((self.s/'autostake').glob('stake.*')); (p/'sync.sh').write_text('bad'); self.assertEqual(m.status(self.s)['status'],'INVALID_EVIDENCE')
    def test_stale_checkpoint(self):
        self.fixture(); self.write(self.s/'run.new',{'test.log':b'new','ledger.log':b'ledger','board.log':b'board','manifest':(self.s/'run.test'/'manifest').read_bytes()}); self.assertEqual(m.status(self.s)['autostake'],'STALE_CHECKPOINT')
