"""Git synchronization for the disposable GitHub Actions checkout only."""
import argparse
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import tempfile
import time
import checkpoints
import state_merge
import offer_audit
import weight_knowledge
import weight_edits
import price_db
import io

# Accept the existing ~28 MB legacy generation during migration; reject unbounded inputs.
RECOVERY_MAX_FILE_BYTES = 64 * 1024 * 1024


def safe_error(value):
    value = re.sub(r"https?://[^\s]+", "[remote URL]", str(value))
    value = re.sub(r"(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)", "***", value)
    return value[-2000:]


class RunnerGit:
    def __init__(self, root, branch):
        self.root, self.branch = Path(root), branch
        self.git("check-ref-format", "refs/heads/" + branch)
        self.remote = "refs/remotes/origin/" + branch

    def git(self, *args, env=None, check=True, binary=False):
        return subprocess.run(["git", *args], cwd=self.root,
                              env={**os.environ, **(env or {})}, check=check,
                              text=not binary, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)

    def fetch(self):
        self.git("fetch", "--no-tags", "origin", "+refs/heads/" + self.branch + ":" + self.remote)
        return self.git("rev-parse", self.remote).stdout.strip()

    def snapshot(self):
        data = self.root / "data"
        files = {}
        has_bundle = (data / checkpoints.FILE).exists() or (data / checkpoints.BACKUP).exists()
        for path in sorted(data.rglob("*")) if data.exists() else []:
            if not path.is_file() or path.is_symlink() or path.suffix == ".tmp":
                continue
            if path.name.startswith('.price-'):continue
            if price_db.PREFIX in path.relative_to(self.root).as_posix():
                try:
                    if path.stat().st_size>price_db.MAX_RECORD:raise ValueError('price shard cap')
                    price_db.validate(json.loads(path.read_bytes()))
                except (OSError,ValueError,TypeError):
                    print('[PRICE_DB] invalid optional shard ignored');continue
            if path.name == weight_edits.FILE:
                try:
                    if path.stat().st_size>weight_edits.MAX_BYTES:raise ValueError('edit size')
                    weight_edits.decode(path.read_bytes())
                except (OSError,ValueError,EOFError):
                    print('[WEIGHT EDIT] optional registry skipped');continue
            if path.name == weight_knowledge.FILE:
                try:
                    if path.stat().st_size > weight_knowledge.MAX_BYTES: raise ValueError('weight knowledge size')
                    weight_knowledge.decode(path.read_bytes())
                except (OSError,ValueError,EOFError):
                    print('[WEIGHT] invalid optional knowledge skipped; checkpoint continues.')
                    continue
            if path.name == offer_audit.FILE:
                try:
                    if path.stat().st_size > offer_audit.MAX_BYTES: raise ValueError('audit size')
                    offer_audit.decode(path.read_bytes())
                except (OSError,ValueError,EOFError):
                    print('[AUDIT] invalid local ledger skipped; checkpoint persistence continues.')
                    continue
            value = path.read_bytes()
            if path.suffix == ".json" and not (has_bundle and path.name in
                    (checkpoints.FILE, checkpoints.BACKUP, 'state.json', 'history.json')):
                # Never persist conflict markers or replace broken state with empty defaults.
                json.loads(value)
            files[path.relative_to(self.root).as_posix()] = value
        if has_bundle:
            # Compatibility exports may be interrupted; the atomic bundle is authoritative.
            store = checkpoints.Store(data)
            state, history = store.load()
            files['data/' + checkpoints.FILE] = json.dumps(store.previous, ensure_ascii=False).encode()
            for archive in (data / 'migrations').glob('pre-compaction-*.json.gz'):
                if not archive.is_symlink():
                    files[archive.relative_to(self.root).as_posix()] = archive.read_bytes()
            if (data / checkpoints.BACKUP).exists():
                files['data/' + checkpoints.BACKUP] = (data / checkpoints.BACKUP).read_bytes()
            if 'data/' + checkpoints.BACKUP in files:
                try:
                    checkpoints.validate_bundle(json.loads(files['data/' + checkpoints.BACKUP]))
                except (ValueError, TypeError):
                    files.pop('data/' + checkpoints.BACKUP)
            files['data/state.json'] = json.dumps(state, ensure_ascii=False).encode()
            files['data/history.json'] = json.dumps(history, ensure_ascii=False).encode()
        else:
            if 'data/state.json' in files:
                checkpoints.validate_state(json.loads(files['data/state.json']))
            if 'data/history.json' in files:
                checkpoints.validate_history(json.loads(files['data/history.json']))
        return price_db.merge_files(files,{},time.time())

    def price_files(self, parent):
        rows=self.git('ls-tree','-r','-l',parent,'--','data/price_db').stdout.splitlines()
        entries=[];total=0
        for row in rows:
            meta,name=row.split('\t',1);_,kind,oid,size=meta.split()
            total+=int(size)
            if kind!='blob' or int(size)>price_db.MAX_RECORD or total>price_db.MAX_BYTES*2:
                raise ValueError('remote price_db input cap')
            entries.append((oid,name))
        if not entries:return {}
        result=subprocess.run(['git','cat-file','--batch'],cwd=self.root,
                              input=('\n'.join(oid for oid,_ in entries)+'\n').encode(),
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=30)
        stream=io.BytesIO(result.stdout);files={}
        for _,name in entries:
            header=stream.readline().split();size=int(header[2])
            files[name]=stream.read(size);stream.read(1)
        return files

    def merge_remote_state(self, files, parent):
        try:files=price_db.merge_files(files,self.price_files(parent),time.time())
        except (OSError,ValueError,TypeError,subprocess.SubprocessError):
            print('[PRICE_DB] optional remote price history unavailable; checkpoint merge continues')
        name='data/'+weight_edits.FILE
        size=self.git('cat-file','-s',parent+':'+name,check=False)
        if size.returncode==0 and int(size.stdout.strip())<=weight_edits.MAX_BYTES:
            remote=self.git('show',parent+':'+name,check=False,binary=True)
            if remote.returncode==0:
                try:
                    weight_edits.decode(remote.stdout);files=dict(files)
                    files[name]=weight_edits.merge_bytes(remote.stdout,files[name]) if name in files else remote.stdout
                except (OSError,ValueError,EOFError):print('[WEIGHT EDIT] optional remote registry ignored')
        name='data/'+weight_knowledge.FILE
        size=self.git('cat-file','-s',parent+':'+name,check=False)
        if size.returncode==0 and int(size.stdout.strip())<=weight_knowledge.MAX_BYTES:
            remote=self.git('show',parent+':'+name,check=False,binary=True)
            if remote.returncode==0:
                try:
                    weight_knowledge.decode(remote.stdout);files=dict(files)
                    files[name]=weight_knowledge.merge_bytes(remote.stdout,files[name]) if name in files else remote.stdout
                except (OSError,ValueError,EOFError):print('[WEIGHT] invalid optional remote knowledge ignored.')
        audit_name = 'data/' + offer_audit.FILE
        size = self.git('cat-file', '-s', parent + ':' + audit_name, check=False)
        if size.returncode == 0 and int(size.stdout.strip()) <= offer_audit.MAX_BYTES:
            remote = self.git('show', parent + ':' + audit_name, check=False, binary=True)
            if remote.returncode == 0:
                try:
                    offer_audit.decode(remote.stdout)
                    files = dict(files)
                    files[audit_name] = (offer_audit.merge_bytes(remote.stdout, files[audit_name])
                                         if audit_name in files else remote.stdout)
                except (OSError,ValueError,EOFError):
                    print('[AUDIT] invalid remote ledger; checkpoint merge continues.')
        def read(ref, name):
            result = self.git('show', ref + ':data/' + name, check=False)
            return json.loads(result.stdout) if result.returncode == 0 else None
        remote_state = read(parent, 'state.json')
        base_state = read('HEAD', 'state.json')
        remote_bundle = read(parent, checkpoints.FILE)
        local_bundle = json.loads(files['data/' + checkpoints.FILE]) if 'data/' + checkpoints.FILE in files else None
        higher_generation = (remote_bundle or {}).get('generation_id', 0) > (local_bundle or {}).get('generation_id', 0)
        remote_history = read(parent, 'history.json')
        base_history = read('HEAD', 'history.json')
        base_bundle = read('HEAD', checkpoints.FILE)
        if (remote_state == base_state and remote_history == base_history
                and remote_bundle == base_bundle and not higher_generation):
            return files
        if remote_state is None and remote_bundle is None:
            return files
        if remote_bundle:
            checkpoints.validate_bundle(remote_bundle)
            remote_state, remote_hist = remote_bundle['state'], remote_bundle['history']
        else:
            remote_hist = read(parent, 'history.json') or {}
        local_state = local_bundle['state'] if local_bundle else json.loads(files['data/state.json'])
        local_hist = local_bundle['history'] if local_bundle else json.loads(files.get('data/history.json',b'{}'))
        if local_state == remote_state and local_hist == remote_hist:
            if higher_generation:
                files = dict(files)
                files['data/' + checkpoints.FILE] = json.dumps(remote_bundle, ensure_ascii=False).encode()
            return files
        merged = state_merge.merge_state(remote_state, local_state)
        history = state_merge.merge_history(remote_hist, local_hist)
        files = dict(files)
        encode = lambda value: json.dumps(value, ensure_ascii=False).encode()
        files['data/state.json'], files['data/history.json'] = encode(merged), encode(history)
        if local_bundle or remote_bundle:
            bundle = {'generation_id': max((local_bundle or {}).get('generation_id',0), (remote_bundle or {}).get('generation_id',0)) + 1,
                      'saved_at': time.time(), 'state': merged, 'history': history}
            files['data/' + checkpoints.FILE] = encode(bundle)
        print('Concurrent remote state merged without overwriting delivery records.')
        return files

    def restore(self, files):
        for path in (self.root/'data/price_db').glob('*/*.json'):
            if path.relative_to(self.root).as_posix() not in files:path.unlink()
        for name, value in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)

    def recover(self):
        for name in ("rebase-merge", "rebase-apply"):
            path = Path(self.git("rev-parse", "--git-path", name).stdout.strip())
            if not path.is_absolute():
                path = self.root / path
            if path.exists():
                self.git("rebase", "--abort")
                break
        if self.git("rev-parse", "--verify", "MERGE_HEAD", check=False).returncode == 0:
            self.git("merge", "--abort")

    def push(self):
        files = self.snapshot()
        if not files:
            return
        # A temporary index builds a state commit on the current remote code tree.
        # No rebase/merge is started and the working checkout is never switched here.
        last_error = "unknown push failure"
        for attempt in range(6):
            try:
                parent = self.fetch()
                current_files = self.merge_remote_state(files, parent)
                with tempfile.TemporaryDirectory(prefix="deals-git-index-") as tmp:
                    env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
                    self.git("read-tree", parent, env=env)
                    old_names=self.git('ls-tree','-r','--name-only',parent,'--','data/price_db').stdout.splitlines()
                    for name in old_names:
                        if name not in current_files:self.git('update-index','--force-remove',name,env=env)
                    for name, value in current_files.items():
                        # Hash the captured snapshot, not files that another process could modify.
                        local = Path(tmp) / "blob"
                        local.write_bytes(value)
                        blob = self.git("hash-object", "-w", str(local)).stdout.strip()
                        self.git("update-index", "--add", "--cacheinfo", "100644", blob, name, env=env)
                    tree = self.git("write-tree", env=env).stdout.strip()
                if tree == self.git("rev-parse", parent + "^{tree}").stdout.strip():
                    return
                commit = self.git("commit-tree", tree, "-p", parent, "-m", "chore: persist deals-bot state").stdout.strip()
                result = self.git("push", "origin", commit + ":refs/heads/" + self.branch, check=False)
                if result.returncode == 0:
                    print("State saved on latest remote commit.")
                    return
                last_error = safe_error(result.stderr or result.stdout or f"exit {result.returncode}")
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as ex:
                last_error = safe_error(ex.stderr or ex.stdout or type(ex).__name__)
            print(f"State push attempt {attempt + 1}/6 failed: {last_error}", flush=True)
            if attempt < 5:
                time.sleep(2 ** (attempt + 1))
        raise RuntimeError("state push failed after 6 attempts; checkpoint required before further publications: " + last_error)

    def restore_checkpoint(self):
        """Recover a newer failed-run checkpoint before any Telegram publications."""
        repo = os.environ["GITHUB_REPOSITORY"]
        def gh(*args):
            return subprocess.check_output(["gh", *args], cwd=self.root, text=True, timeout=120)
        from datetime import datetime
        from urllib.parse import quote
        artifacts = json.loads(gh("api", f"repos/{repo}/actions/artifacts?per_page=100"))["artifacts"]
        artifacts = [a for a in artifacts if not a.get("expired")
                     and a["name"] == "deals-state-" + str(a.get("workflow_run", {}).get("id"))
                     and a.get("workflow_run", {}).get("head_branch") == self.branch]
        if not artifacts:
            print("No recovery checkpoint required.")
            return
        latest = max(artifacts, key=lambda a: a["created_at"])
        commits = json.loads(gh("api", f"repos/{repo}/commits?sha={quote(self.branch, safe='')}&path=data/state.json&per_page=1"))
        stamp = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))
        if commits and stamp(latest["created_at"]) <= stamp(commits[0]["commit"]["committer"]["date"]):
            print("Repository state is newer than the recovery checkpoint.")
            return
        with tempfile.TemporaryDirectory(prefix="deals-recovery-") as tmp:
            gh("run", "download", str(latest["workflow_run"]["id"]), "--repo", repo,
               "--name", latest["name"], "--dir", tmp)
            recovered = {}
            for name in ("state.json", "history.json", "seen.json", checkpoints.FILE, checkpoints.BACKUP):
                path = Path(tmp) / name
                if not path.exists():
                    path = Path(tmp) / "data" / name
                if path.exists():
                    if path.is_symlink() or path.stat().st_size > RECOVERY_MAX_FILE_BYTES:
                        raise ValueError("invalid checkpoint file: " + name)
                    value = path.read_bytes()
                    recovered["data/" + name] = value
            bundle = None
            has_bundle = any('data/' + name in recovered for name in (checkpoints.FILE, checkpoints.BACKUP))
            for name in (checkpoints.FILE, checkpoints.BACKUP):
                if 'data/' + name not in recovered:
                    continue
                try:
                    candidate = checkpoints.validate_bundle(json.loads(recovered['data/' + name]))
                    if bundle is None:
                        bundle = candidate
                except (ValueError, TypeError):
                    recovered.pop('data/' + name)
            if has_bundle and bundle is None:
                raise checkpoints.CheckpointError('no valid atomic recovery generation')
            if bundle is not None:
                recovered['data/' + checkpoints.FILE] = json.dumps(bundle, ensure_ascii=False).encode()
                recovered['data/state.json'] = json.dumps(bundle['state'], ensure_ascii=False).encode()
                recovered['data/history.json'] = json.dumps(bundle['history'], ensure_ascii=False).encode()
            if not {"data/state.json", "data/history.json"} <= recovered.keys():
                raise ValueError("incomplete recovery checkpoint; stopping before publication")
            checkpoints.validate_state(json.loads(recovered['data/state.json']))
            checkpoints.validate_history(json.loads(recovered['data/history.json']))
            local = self.snapshot()
            if 'data/state.json' in local:
                recovered['data/state.json'] = json.dumps(state_merge.merge_state(
                    json.loads(local['data/state.json']), json.loads(recovered['data/state.json'])), ensure_ascii=False).encode()
                recovered['data/history.json'] = json.dumps(state_merge.merge_history(
                    json.loads(local.get('data/history.json', b'{}')), json.loads(recovered['data/history.json'])), ensure_ascii=False).encode()
            if 'data/' + checkpoints.FILE in recovered:
                bundle = json.loads(recovered['data/' + checkpoints.FILE])
                bundle['generation_id'] = max(bundle['generation_id'],
                    json.loads(local.get('data/' + checkpoints.FILE, b'{}')).get('generation_id', 0)) + 1
                bundle['state'], bundle['history'] = json.loads(recovered['data/state.json']), json.loads(recovered['data/history.json'])
                recovered['data/' + checkpoints.FILE] = json.dumps(bundle, ensure_ascii=False).encode()
            elif (self.root / 'data' / checkpoints.FILE).exists():
                # A legacy artifact must not be hidden by an older local canonical bundle.
                store = checkpoints.Store(self.root / 'data')
                store.load()
                store.save(json.loads(recovered['data/state.json']), json.loads(recovered['data/history.json']))
                recovered.pop('data/' + checkpoints.BACKUP, None)
            audit_name = 'data/' + offer_audit.FILE
            audit_path = Path(tmp) / offer_audit.FILE
            if not audit_path.exists(): audit_path = Path(tmp) / 'data' / offer_audit.FILE
            if audit_path.exists():
                try:
                    if audit_path.is_symlink() or audit_path.stat().st_size > offer_audit.MAX_BYTES:
                        raise ValueError('audit recovery size')
                    value = audit_path.read_bytes();offer_audit.decode(value)
                    recovered[audit_name] = offer_audit.merge_bytes(local[audit_name], value) if audit_name in local else value
                except (OSError,ValueError,EOFError):
                    print('[AUDIT] optional recovery ledger unavailable; checkpoint recovery continues.')
            name='data/'+weight_knowledge.FILE
            path=Path(tmp)/weight_knowledge.FILE
            if not path.exists():path=Path(tmp)/'data'/weight_knowledge.FILE
            if path.exists():
                try:
                    if path.is_symlink() or path.stat().st_size>weight_knowledge.MAX_BYTES:raise ValueError('weight knowledge size')
                    value=path.read_bytes();weight_knowledge.decode(value)
                    recovered[name]=weight_knowledge.merge_bytes(local[name],value) if name in local else value
                except (OSError,ValueError,EOFError):print('[WEIGHT] optional artifact knowledge ignored.')
            name='data/'+weight_edits.FILE
            path=Path(tmp)/weight_edits.FILE
            if not path.exists():path=Path(tmp)/'data'/weight_edits.FILE
            if path.exists():
                try:
                    if path.is_symlink() or path.stat().st_size>weight_edits.MAX_BYTES:raise ValueError('edit size')
                    value=path.read_bytes();weight_edits.decode(value)
                    recovered[name]=weight_edits.merge_bytes(local[name],value) if name in local else value
                except (OSError,ValueError,EOFError):print('[WEIGHT EDIT] optional artifact ignored')
            try:
                roots=[Path(tmp)/'price_db',Path(tmp)/'data/price_db']
                recovered_prices={}
                for root in roots:
                    for key,record in price_db.GitShards(root).load_all().items():
                        recovered_prices.update({price_db.PREFIX+name:price_db.encode(r) for name,r in price_db.shards(record).items()})
                merged_prices=price_db.merge_files(local,recovered_prices,time.time())
                recovered.update({k:v for k,v in merged_prices.items() if k.startswith(price_db.PREFIX)})
            except (OSError,ValueError,TypeError):
                recovered.update({k:v for k,v in local.items() if k.startswith(price_db.PREFIX)})
                print('[PRICE_DB] optional artifact history unavailable')
            self.restore(recovered)
        print("Recovered newer state from " + latest["name"] + ".")

    def sync(self):
        files = self.snapshot()
        # Keep a recovery copy outside the checkout before abort/reset.
        backup = Path(tempfile.mkdtemp(prefix="deals-state-backup-"))
        for name, value in files.items():
            path = backup / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        try:
            self.recover()
            head = self.fetch()
            self.validate_code(head)
            files = self.merge_remote_state(files, head)
            # This reset is restricted by main() to an ephemeral Actions runner.
            self.git("reset", "--hard", head)
        finally:
            self.restore(files)
        shutil.rmtree(backup)
        print("Code synchronized; local data preserved.")

    def validate_code(self, head):
        """Reject a broken remote tree before replacing the working checkout."""
        names = self.git("ls-tree", "-r", "--name-only", "-z", head).stdout.split("\0")
        for name in names:
            if name.endswith(".py"):
                source = self.git("show", head + ":" + name).stdout
                compile(source, name, "exec")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("push", "sync", "restore-checkpoint"))
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("this helper may only run in the disposable GitHub Actions checkout")
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve()
    if root.resolve() != workspace:
        parser.error("repository does not match GITHUB_WORKSPACE")
    runner = RunnerGit(root, os.environ["GITHUB_REF_NAME"])
    runner.git("config", "user.name", "deals-bot")
    runner.git("config", "user.email", "deals-bot@users.noreply.github.com")
    getattr(runner, args.action.replace("-", "_"))()


if __name__ == "__main__":
    main()
