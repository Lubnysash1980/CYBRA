#!/usr/bin/env python3
"""Versioned CYBRA read-only Board -> Ledger integration; no contract changes."""
import argparse, fcntl, hashlib, json, os, re, stat, subprocess, tempfile, time, uuid
from pathlib import Path
SHA=re.compile(r"[0-9a-f]{40}")
HASH=re.compile(r"[0-9a-f]{64}")
HOME=Path.home()
BOARD="bd9c71202163a6742dcaffc21af80c7edccb4016"
LEDGER="f019c4008679f26a6a2d91ee798605a2e10e0aff"
RUN=HOME/".local/state/cybra-action-ledger/run.2GQDnryp"
EVIDENCE_FILES={"manifest","ledger.log","ledger-base.log","board.log","ledger-results/results.json","ledger-results/summary.md"}
def need(condition,message):
    if not condition: raise ValueError(message)
def private_file(p):
    need(p.is_absolute() and not p.is_symlink() and p.is_file(),"private file required")
    need(p.stat().st_uid==os.getuid() and stat.S_IMODE(p.stat().st_mode)==0o600,"private file must be owner-owned 0600")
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
def verify_local():
    # Owner-local fixture proof, not an encrypted remote CI attestation.
    need(RUN.is_dir() and RUN.resolve()==RUN,"accepted run missing or symlinked")
    sums=RUN/"SHA256SUMS"
    need(sums.is_file() and not sums.is_symlink(),"checksum list missing")
    found=set()
    for line in sums.read_text().splitlines():
        digest,sep,name=line.partition("  ")
        need(sep and HASH.fullmatch(digest) and name in EVIDENCE_FILES and name not in found,"invalid checksum inventory")
        path=RUN/name
        need(path.resolve()==path and path.is_file() and file_hash(path)==digest,"fixture evidence checksum mismatch")
        found.add(name)
    need(found==EVIDENCE_FILES,"fixture evidence incomplete")
    manifest=dict(line.split("=",1) for line in (RUN/"manifest").read_text().splitlines())
    need(manifest=={"board_commit":BOARD,"ledger_commit":LEDGER,"exit_code":"0","production_ready":"false"},"fixture manifest mismatch")
    board,ledger=RUN/"cybra-ads",RUN/"cybra-node"
    checkout(board,BOARD); checkout(ledger,LEDGER)
    result=command(["python3","-B","-c","import json,sys; from pathlib import Path; from ops.cybra_hub_supervisor import verify_qa_receipt,source_revision; assert source_revision()==sys.argv[2]; print(json.dumps(verify_qa_receipt(json.loads(Path(sys.argv[1]).read_text()),sys.argv[2])))",str(RUN/"ledger-results/results.json"),LEDGER],ledger)
    tests,mapped=json.loads(result)
    need(type(tests) is int and tests>=281 and mapped==50,"independent QA receipt rejected")
    marker="BOARD_ACTION_FIXTURE_PASS board="+BOARD+" ledger="+LEDGER+" production_ready=false live_sync=false"
    need(marker in (RUN/"board.log").read_text().splitlines(),"Board gate missing")
    base=(RUN/"ledger-base.log").read_text()
    need('"status": "verified"' in base and '"status": "verified_sandbox_only"' in base,"Base/repair fixture evidence missing")
    return {"status":"local_fixture_verified","tests":tests,"mapped":mapped,"board_sha":BOARD,"ledger_sha":LEDGER,"evidence_sha256":file_hash(sums),"native_hardlink_application_verified":False,"production_ready":False,"live_sync":False}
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
    verify_local()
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
def mode_state(root):
    p=root/"mode.json"
    if not p.exists() and not p.is_symlink():
        return {"schema":1,"mode":"test","live_sync":False,"financial_posting":False,"production_ready":False,"snapshot_id":None}
    value=json.loads(private_file(p).read_text())
    need(value.get("schema")==1 and value.get("mode") in ("test","real-readonly") and value.get("financial_posting") is False and value.get("production_ready") is False,"invalid mode state")
    need(value.get("live_sync") is (value["mode"]=="real-readonly"),"mode scope mismatch")
    return value

def activate_mode(config,root,mode):
    if mode=="test":
        proof=verify_local()
        value={"schema":1,"mode":"test","live_sync":False,"financial_posting":False,"production_ready":False,"snapshot_id":None,"evidence_sha256":proof["evidence_sha256"],"timestamp":int(time.time())}
    else:
        # Never mark real mode on a fixture, absent configuration, invalid
        # signature or failed independent audit. Do not fall back silently.
        out=sync(config,root)
        value={"schema":1,"mode":"real-readonly","live_sync":True,"financial_posting":False,"production_ready":False,"snapshot_id":out["snapshot_id"],"orders":out["orders"],"source_sha256":out["source_sha256"],"journal_sha256":out["journal_sha256"],"board_sha":BOARD,"ledger_sha":LEDGER,"timestamp":out["timestamp"]}
    atomic(root/"mode.json",value)
    return value

def main():
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group()
    group.add_argument("--verify-local",action="store_true")
    group.add_argument("--mode",choices=("test","real-readonly","status"))
    p.add_argument("--config",type=Path,default=HOME/".config/cybra-ledger/sync-v4.json")
    a=p.parse_args()
    if a.verify_local: print(json.dumps(verify_local(),sort_keys=True)); return
    os.umask(0o077)
    root=HOME/".local/state/cybra-ledger-v4"
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    need(not root.is_symlink() and root.resolve()==root and root.stat().st_uid==os.getuid(),"unsafe state directory")
    root.chmod(0o700)
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            if a.mode=="status" or a.mode is None:
                print(json.dumps(mode_state(root),sort_keys=True)); return
            out=activate_mode(a.config,root,a.mode)
            atomic(root/"health.json",{"state":"ok","timestamp":int(time.time()),"mode":out["mode"],"snapshot_id":out["snapshot_id"]})
            print(json.dumps(out,sort_keys=True))
        except Exception as exc:
            atomic(root/"health.json",{"state":"blocked","timestamp":int(time.time()),"requested_mode":a.mode,"error_type":type(exc).__name__})
            raise SystemExit("MODE_SWITCH_BLOCKED: "+(str(exc) if isinstance(exc,ValueError) and not isinstance(exc,json.JSONDecodeError) else type(exc).__name__))
if __name__=="__main__": main()
