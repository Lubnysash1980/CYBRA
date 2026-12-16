import importlib.util,json,os,shutil,subprocess,tempfile,unittest,tarfile,io
from pathlib import Path
P=Path(__file__).resolve().with_name('cybra-autopack.py')
spec=importlib.util.spec_from_file_location('a',P); a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
def git(p,*args):
 return subprocess.check_output(['git','-C',str(p),*args],stderr=subprocess.DEVNULL,text=True).strip()
class Test(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.t=Path(self.tmp.name)
  self.src=self.t/'source';self.src.mkdir();git(self.src,'init','-b','main');git(self.src,'config','user.name','Test');git(self.src,'config','user.email','test@example.invalid');(self.src/'a').write_text('a');git(self.src,'add','a');git(self.src,'commit','-m','first');git(self.src,'branch','feature');git(self.src,'tag','v1');self.remote=self.t/'remote.git';git(self.t,'clone','--bare',str(self.src),str(self.remote));self.store=self.t/'store';self.store.mkdir();(self.store/'remotes.json').write_text(json.dumps({'test':str(self.remote)}))
 def upd(self,roots=[],local_only=False):
  a.update(self.store,roots,local_only);return a.selected(self.store)
 def test_full_mirror_and_restore(self):
  p=self.upd(); dest=self.t/'restored';a.restore(p,dest);r=next(dest.glob('*.git'));self.assertEqual(git(r,'show-ref','--heads','--tags'),git(self.remote,'show-ref','--heads','--tags'));self.assertEqual(git(r,'symbolic-ref','HEAD'),'refs/heads/main')
 def test_incremental_and_old(self):
  old=self.upd();old_bytes=(old/'SHA256SUMS').read_bytes();git(self.src,'checkout','-b','next');(self.src/'a').write_text('b');git(self.src,'commit','-am','next');git(self.src,'push',str(self.remote),'next');git(self.remote,'branch','-D','feature');new=self.upd();self.assertNotEqual(old,new);self.assertEqual((old/'SHA256SUMS').read_bytes(),old_bytes);rows=a.load(new)['repositories'];self.assertIn('refs/heads/next',rows[0]['ref_map']);self.assertNotIn('refs/heads/feature',rows[0]['ref_map']);self.assertIn('refs/heads/feature',a.load(old)['repositories'][0]['ref_map'])
 def test_moved_store_offline(self):
  self.upd();moved=self.t/'moved';self.store.rename(moved);shutil.rmtree(self.remote);a.restore(a.selected(moved),self.t/'restored');self.assertTrue((self.t/'restored'/'RESTORED.json').is_file())
 def test_local_detached_stash(self):
  (self.src/'a').write_text('changed');git(self.src,'stash');git(self.src,'checkout','--detach','HEAD');p=self.upd([self.src],True);a.restore(p,self.t/'restored');r=next((self.t/'restored').glob('*.git'));self.assertEqual(git(r,'rev-parse','HEAD'),git(self.src,'rev-parse','HEAD'));self.assertEqual(git(r,'rev-parse','refs/stash'),git(self.src,'rev-parse','refs/stash'))
 def test_failed_update_preserves_pointer(self):
  old=self.upd();shutil.rmtree(self.remote);witherr=False
  try:self.upd()
  except (ValueError,RuntimeError):witherr=True
  self.assertTrue(witherr);self.assertEqual(a.selected(self.store),old);a.load(old)
 def test_corrupt(self):
  p=self.upd();part=next(p.glob('*.part-*'));part.write_bytes(b'bad');self.assertRaises(ValueError,a.load,p)
 def test_no_overwrite(self):
  p=self.upd();dest=self.t/'existing';dest.mkdir();(dest/'keep').write_text('safe');self.assertRaises(ValueError,a.restore,p,dest);self.assertEqual((dest/'keep').read_text(),'safe')
 def test_path_traversal(self):
  p=self.t/'bad';p.mkdir();part=p/'bad.tar.gz.part-00000';
  with tarfile.open(part,'w:gz') as tar:
   info=tarfile.TarInfo('bad.git/../../outside');info.size=3;tar.addfile(info,io.BytesIO(b'bad'))
  self.assertRaises(ValueError,a.extract,p,{'archive':'bad.git','parts':[part.name]},self.t/'extract');self.assertFalse((self.t/'outside').exists())
 def test_shallow(self):
  (self.src/'a').write_text('two');git(self.src,'commit','-am','second');git(self.src,'push',str(self.remote),'main');shallow=self.t/'shallow';git(self.t,'clone','--depth=1',self.remote.as_uri(),str(shallow));p=self.upd([shallow],True);a.restore(p,self.t/'restored');r=next((self.t/'restored').glob('*.git'));self.assertEqual(git(r,'rev-parse','--is-shallow-repository'),'true')
 def test_portable_copy(self):
  p=self.upd();dest=self.t/'copy';a.copy_pack(self.store,dest);a.copy_pack(self.store,dest);self.assertEqual(a.selected(dest/'git-store').name,p.name);self.assertTrue((dest/'cybra-autopack.py').is_file());shutil.rmtree(self.remote);a.restore(a.selected(dest/'git-store'),self.t/'restored')
 def test_split_parts(self):
  old=a.b.CHUNK;a.b.CHUNK=128
  try:
   p=self.upd();self.assertGreater(len(a.load(p)['repositories'][0]['parts']),1);a.restore(p,self.t/'restored')
  finally:a.b.CHUNK=old
if __name__=='__main__':unittest.main(verbosity=2)
