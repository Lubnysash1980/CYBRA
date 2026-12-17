#!/usr/bin/env python3
"""Versioned CYBRA read-only Board -> Ledger integration; no contract changes."""
import argparse, fcntl, hashlib, json, os, re, stat, subprocess, tempfile, time, uuid
from pathlib import Path
SHA=re.compile(r"[0-9a-f]{40}")
HASH=re.compile(r"[0-9a-f]{64}")
HOME=Path.home()
BOARD="39a4c40dc7da418d7e70d97af45b578f6c2a448d"
LEDGER="d53c73ccf8e8fe4aa4074508fd49bc0fa138ac96"
REQUEST="ledger-9e06b624d6274b16"
def need(condition,message):
    if not condition: raise ValueError(message)
def private_file(p):
    need(p.is_absolute() and not p.is_symlink() and p.is_file(),"private file required")
    need(stat.S_IMODE(p.stat().st_mode)==0o600,"private file must be 0600")
    return p
def command(args,cwd=None,timeout=900):
    env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","TMPDIR","PREFIX","LD_PRELOAD","LD_LIBRARY_PATH","ANDROID_ROOT","ANDROID_DATA","ANDROID_RUNTIME_ROOT","ANDROID_ART_ROOT","ANDROID_I18N_ROOT","ANDROID_TZDATA_ROOT") or k.startswith(("TERMUX__","TERMUX_EXEC__"))}
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",GIT_OPTIONAL_LOCKS="0",GIT_TERMINAL_PROMPT="0")
    p=subprocess.run(args,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
    if p.returncode: raise ValueError("subprocess failed: "+Path(args[0]).name+" exit="+str(p.returncode))
    return p.stdout
def checkout(p,sha):
    need(p.is_absolute() and p.resolve()==p and p.is_dir(),"canonical checkout required")
    need(command(["git","rev-parse","--show-toplevel"],p).decode().strip()==str(p),"checkout root")
    need(command(["git","rev-parse","HEAD"],p).decode().strip()==sha,"checkout revision")
    need(not command(["git","status","--porcelain","--untracked-files=normal"],p),"checkout dirty")
def file_hash(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def verify_receipt(r):
    need(r.get("request_id")==REQUEST and r.get("operation")=="verify-ledger","wrong acceptance receipt")
    need(r.get("board_sha")==BOARD and r.get("ledger_sha")==LEDGER,"wrong acceptance pins")
    need(r.get("state")=="fixture_pass" and type(r.get("exit_code")) is int and r["exit_code"]==0,"fixture gate not passed")
    need(isinstance(r.get("evidence_sha256"),str) and HASH.fullmatch(r["evidence_sha256"]),"missing fixture evidence")
    need(r.get("production_ready") is False and r.get("live_sync") is False,"invalid fixture scope")
def atomic(p,obj):
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix=".tmp-")
    try:
        with os.fdopen(fd,"w") as f: json.dump(obj,f,sort_keys=True); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def sync(config,root):
    c=json.loads(private_file(config).read_text())
    need(set(c)=={"schema","board_checkout","ledger_checkout","origin","token_file","policy_file","policy_sha256","account_sha256","enabled"} and c["schema"]==1 and c["enabled"] is True,"owner config not enabled")
    board=Path(c["board_checkout"]); ledger=Path(c["ledger_checkout"])
    checkout(board,BOARD); checkout(ledger,LEDGER)
    token=private_file(Path(c["token_file"])); policy=private_file(Path(c["policy_file"]))
    for p in (root,config,token,policy):
        need(all(not p.resolve().is_relative_to(x) for x in (board,ledger)),"private material outside checkouts required")
    need(HASH.fullmatch(c["policy_sha256"]) and HASH.fullmatch(c["account_sha256"]),"independent trust pins required")
    need(file_hash(policy)==c["policy_sha256"],"trust policy mismatch")
    rec=private_file(HOME/".local/state/cybra-action-request"/(REQUEST+".json"))
    verify_receipt(json.loads(rec.read_text()))
    sid="cybra-v4-"+uuid.uuid4().hex
    dest=root/sid
    out=command(["node","scripts/ledger-bridge.mjs","sync-v4",str(ledger),LEDGER,c["origin"],str(token),str(policy),c["policy_sha256"],c["account_sha256"],sid,str(dest)],board)
    result=json.loads(out)
    need(result.get("status")=="signed_source_and_ledger_staged" and result.get("schema")==4 and result.get("ledger_commit")==LEDGER and result.get("snapshot_id")==sid and result.get("signature_verified") is True and result.get("financial_posting") is False,"invalid sync receipt")
    need(type(result.get("orders")) is int and 0<=result["orders"]<=2000,"invalid orders count")
    source=dest/"signed-board-export.json"; journal=dest/"ledger"/"ledger.jsonl"
    need(dest.is_dir() and not dest.is_symlink() and source.is_file() and not source.is_symlink() and journal.is_file() and not journal.is_symlink(),"missing immutable snapshot")
    need(file_hash(source)==result.get("source_sha256"),"source checksum mismatch")
    report=json.loads(command(["python3","-B","qa/ledger_source_trust.py","audit",str(source),result["source_sha256"],str(policy),c["policy_sha256"],c["account_sha256"],"--snapshot-id",sid,"--ledger-folder",str(dest/"ledger")],ledger))
    need(report.get("status")=="signed_source_and_ledger_verified_offline" and report.get("orders")==result["orders"],"independent audit failed")
    checkout(board,BOARD); checkout(ledger,LEDGER)
    pointer={"schema":4,"snapshot_id":sid,"orders":result["orders"],"source_sha256":result["source_sha256"],"journal_sha256":file_hash(journal),"board_sha":BOARD,"ledger_sha":LEDGER,"timestamp":int(time.time()),"read_only":True,"financial_posting":False}
    atomic(root/"latest.json",pointer)
    return pointer
def self_test():
    r={"request_id":REQUEST,"operation":"verify-ledger","board_sha":BOARD,"ledger_sha":LEDGER,"state":"fixture_pass","exit_code":0,"evidence_sha256":"a"*64,"production_ready":False,"live_sync":False}
    verify_receipt(r)
    for bad in ({"state":"failed"},{"board_sha":"b"*40},{"exit_code":True},{"evidence_sha256":None},{"production_ready":True}):
        try: verify_receipt({**r,**bad})
        except ValueError: continue
        raise AssertionError("bad receipt accepted")
    print("PASS acceptance receipt validation")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--config",type=Path,default=HOME/".config/cybra-ledger/sync-v4.json")
    a=p.parse_args()
    if a.self_test: self_test(); return
    os.umask(0o077)
    root=HOME/".local/state/cybra-ledger-v4"
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    need(not root.is_symlink() and root.resolve()==root,"unsafe state directory")
    root.chmod(0o700)
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            out=sync(a.config,root)
            atomic(root/"health.json",{"state":"ok","timestamp":int(time.time()),"snapshot_id":out["snapshot_id"]})
            print(json.dumps(out,sort_keys=True))
        except Exception as exc:
            atomic(root/"health.json",{"state":"blocked","timestamp":int(time.time()),"error_type":type(exc).__name__})
            raise SystemExit("SYNC_BLOCKED: "+(str(exc) if isinstance(exc,ValueError) and not isinstance(exc,json.JSONDecodeError) else type(exc).__name__))
if __name__=="__main__": main()
