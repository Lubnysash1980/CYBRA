import importlib.util, json, os, shutil, subprocess, tempfile, time, unittest
from pathlib import Path
from cryptography.exceptions import InvalidTag
P=Path(__file__).with_name('cybra-controller.py');spec=importlib.util.spec_from_file_location('c',P);c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

def git(p,*args):return subprocess.check_output(['git','-C',str(p),*args],stderr=subprocess.DEVNULL,text=True).strip()
class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.t=Path(self.tmp.name);self.state=c.private_state(self.t/'state');self.k=c.key_at(self.state,True)
        self.src=self.t/'repo';self.src.mkdir();git(self.src,'init','-b','main');git(self.src,'config','user.name','Test');git(self.src,'config','user.email','test@example.invalid');(self.src/'secret.txt').write_text('SECRET-CONTENT-NOT-PUBLIC');git(self.src,'add','.');git(self.src,'commit','-m','test');git(self.src,'branch','feature');git(self.src,'tag','v1')
        self.remote=self.t/'remote.git';git(self.t,'clone','--bare',str(self.src),str(self.remote));self.v1=self.t/'vault1';self.v2=self.t/'vault2';self.v1.mkdir();self.v2.mkdir();self.ids=[c.media_id(v,self.k,True) for v in [self.v1,self.v2]]
        self.slots=[{'name':n,'path':str(v),'vault_id':i,'period':7200,'first_due':0} for n,v,i in zip(['A','B'],[self.v1,self.v2],self.ids)]
        self.config={'slots':self.slots,'roots':[str(self.src)],'local_only':False,'remotes':{'test':str(self.remote)}};c.save_config(self.state,self.k,self.config)
    def tick(self,name='A'):return c.tick(self.state,self.k,name,delays=(0,0,0))
    def gen(self,v=None):return c.current(v or self.v1,self.k)
    def corrupt(self,v=None):
        v=v or self.v1;f=next((v/self.gen(v)).glob('*.bin'));data=bytearray(f.read_bytes());data[-1]^=1;f.write_bytes(data)
    def test_key_private_and_wrong_key(self):
        self.assertEqual((self.state/'key.bin').stat().st_mode&0o777,0o600);self.assertEqual(self.k,c.key_at(self.state));self.tick();self.assertRaises(InvalidTag,c.audit,self.v1,os.urandom(32))
    def test_roundtrip_all_refs_and_offline(self):
        self.assertEqual(self.tick(),0);info=c.audit(self.v1,self.k);self.assertEqual(info['repositories'],2);shutil.rmtree(self.remote);dest=self.t/'restore';c.restore_selected(self.v1,self.k,dest,self.state,delays=(0,0,0));rows=json.loads((dest/'RESTORED.json').read_text())['repositories'];r=next(x for x in rows if x['kind']=='remote');self.assertEqual(git(dest/r['archive'],'show-ref','--heads','--tags'),git(self.src,'show-ref','--heads','--tags'))
    def test_ciphertext_no_paths_or_content(self):
        self.tick();data=b''.join(p.read_bytes() for p in self.v1.rglob('*') if p.is_file());self.assertNotIn(b'SECRET-CONTENT-NOT-PUBLIC',data);self.assertNotIn(b'refs/heads/feature',data);self.assertNotIn(str(self.src).encode(),data);self.assertNotIn(self.k,data)
    def test_failed_fetch_keeps_previous_and_backoff(self):
        self.tick();g=self.gen();shutil.rmtree(self.remote);self.assertEqual(self.tick(),2);self.assertEqual(self.gen(),g);r=c.statefile(self.state,self.k)['A'];self.assertEqual(r['status'],'UPDATE_DEFERRED');self.assertGreater(r['next_due'],time.time()+7100)
    def test_corruption_recover_peer_and_keep_peer(self):
        self.tick('A');self.tick('B');peer=self.gen(self.v2);bad=self.gen();self.corrupt();self.assertRaises(InvalidTag,c.audit,self.v1,self.k);shutil.rmtree(self.remote);self.assertEqual(self.tick(),2);self.assertNotEqual(self.gen(),bad);self.assertTrue((self.v1/bad).is_dir());self.assertEqual(self.gen(self.v2),peer);c.audit(self.v1,self.k);c.audit(self.v2,self.k)
    def test_rollback_prior(self):
        self.tick();old=self.gen();self.tick();bad=self.gen();self.corrupt();shutil.rmtree(self.remote);self.tick();self.assertEqual(self.gen(),old);self.assertTrue((self.v1/bad).exists())
    def test_truncated_ciphertext_rejected(self):
        self.tick();f=next((self.v1/self.gen()).glob('*.bin'));f.write_bytes(f.read_bytes()[:-5]);self.assertRaises(ValueError,c.audit,self.v1,self.k)
    def test_request_response_encrypted_and_pids(self):
        self.tick();r=c.statefile(self.state,self.k)['A'];rid=r['request_id'];req=c.get(self.state/(rid+'.request.enc'),self.k,b'request');rsp=c.get(self.state/(rid+'.response.enc'),self.k,b'response');self.assertEqual(req['request_id'],rsp['request_id']);self.assertNotEqual(req['controller']['pid'],rsp['worker_pid']);self.assertNotIn(b'AUDIT_REPAIR_UPDATE',(self.state/(rid+'.request.enc')).read_bytes());self.assertRaises(InvalidTag,c.get,self.state/(rid+'.response.enc'),self.k,b'request')
    def test_independent_due_and_lock(self):
        self.tick('A');self.assertNotIn('B',c.statefile(self.state,self.k));c.tick(self.state,self.k,delays=(0,0,0));self.assertIn('B',c.statefile(self.state,self.k));self.assertEqual(c.tick(self.state,self.k),0)
        import fcntl
        with (self.state/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);self.assertEqual(c.tick(self.state,self.k,'A'),75)
    def test_missing_media_not_recreated(self):
        self.v1.rename(self.t/'detached');self.v1.mkdir();self.assertEqual(self.tick(),2);self.assertEqual(list(self.v1.iterdir()),[])
    def test_restore_no_overwrite(self):
        self.tick();dest=self.t/'existing';dest.mkdir();(dest/'keep').write_text('keep');self.assertRaises(ValueError,c.restore_selected,self.v1,self.k,dest,self.state);self.assertEqual((dest/'keep').read_text(),'keep')
    def test_interrupted_state_resumes(self):
        c.store_status(self.state,self.k,{'A':{'status':'RUNNING','request_id':'a'*32,'next_due':time.time()+7200}});self.assertEqual(c.tick(self.state,self.k,'A',delays=(0,0,0)),0);self.assertEqual(c.statefile(self.state,self.k)['A']['status'],'HEALTHY')
    def test_relocation_with_key(self):
        self.tick();new=self.t/'moved';self.v1.rename(new);self.assertEqual(c.media_id(new,self.k),self.ids[0]);c.audit(new,self.k);c.restore_selected(new,self.k,self.t/'restore',self.state,delays=(0,0,0))
    def test_offline_fallback_and_partial(self):
        self.tick();old=self.gen();self.tick();self.corrupt();dest=self.t/'partial';c.restore_selected(self.v1,self.k,dest,self.state,delays=(0,0,0),repo='test');data=json.loads((dest/'RESTORED.json').read_text());self.assertEqual(data['generation'],old);self.assertEqual(len(data['repositories']),1)
if __name__=='__main__':unittest.main(verbosity=2)
