import importlib.util, shutil, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('controller',Path(__file__).with_name('cybra-controller.py'))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.t=Path(t.name)
        self.state=c.private_state(self.t/'state');self.k=c.key_at(self.state,True)
        self.root=self.t/'mount';self.root.mkdir();self.old=self.t/'old';self.old.mkdir()
        self.ident=c.media_id(self.old,self.k,True)
        self.slot={'name':'usb','path':str(self.old),'vault_id':self.ident,'period':10800,'first_due':0}
        self.config={'slots':[self.slot],'roots':[],'local_only':True,'remotes':None,'discovery_roots':[str(self.root)]}
    def find(self):return c.d.discover(self.config,self.state,self.k,c.media_id,[self.root])[0]
    def test_known_ready(self):self.assertTrue(self.find()['ready'])
    def test_relocated(self):
        p=self.root/'CYBRA-VAULT';self.old.rename(p);r=self.find();self.assertEqual(r['status'],'RELOCATED');self.assertEqual(self.slot['path'],str(p))
    def test_missing_no_create(self):
        shutil.rmtree(self.old);self.assertFalse(self.find()['ready']);self.assertFalse(self.old.exists())
    def test_unknown_never_enrolled(self):
        shutil.rmtree(self.old);p=self.root/'unknown';p.mkdir();c.media_id(p,self.k,True);before=list(p.iterdir());self.assertFalse(self.find()['ready']);self.assertEqual(list(p.iterdir()),before);self.assertEqual(len(self.config['slots']),1)
    def test_ambiguous(self):
        shutil.copytree(self.old,self.root/'one');self.old.rename(self.root/'two');self.assertEqual(self.find()['status'],'AMBIGUOUS_MEDIA');self.assertEqual(self.slot['path'],str(self.old))
    def test_old_path_preferred(self):
        shutil.copytree(self.old,self.root/'copy');self.assertEqual(self.find()['path'],str(self.old))
    def test_wrong_key(self):
        shutil.rmtree(self.old);p=self.root/'wrong';p.mkdir();c.media_id(p,b'x'*32,True);self.assertFalse(self.find()['ready'])
    def test_symlink_inside_scan(self):
        p=self.t/'outside';self.old.rename(p);(self.root/'link').symlink_to(p,target_is_directory=True);self.assertFalse(self.find()['ready'])
    def test_readonly_skipped(self):
        with patch.object(c.d,'probe',return_value={'writable_hint':False,'free_bytes':100,'filesystem':1}):self.assertEqual(self.find()['status'],'READ_ONLY_OR_FULL')
    def test_tick_missing_keeps_due_and_reconnect(self):
        c.save_config(self.state,self.k,self.config);self.old.rename(self.t/'offline');c.store_status(self.state,self.k,{'usb':{'next_due':123,'status':'HEALTHY'}})
        with patch.object(c.d,'roots',return_value=[self.root]):self.assertEqual(c.tick(self.state,self.k,'usb'),2)
        self.assertEqual(c.statefile(self.state,self.k)['usb']['next_due'],123)
        (self.t/'offline').rename(self.root/'returned')
        with patch.object(c.d,'roots',return_value=[self.root]):r=c.discover_locked(self.state,self.k,c.config(self.state,self.k))
        self.assertTrue(r['slots'][0]['ready']);self.assertEqual(c.config(self.state,self.k)['slots'][0]['path'],str(self.root/'returned'))
        self.assertEqual(c.statefile(self.state,self.k)['usb']['next_due'],123)

if __name__=='__main__':unittest.main()
