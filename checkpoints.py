"""Atomic state + history generations, with strict legacy migration and recovery."""
import copy
import gzip
import hashlib
import cache_retention
import json
import math
import os
from pathlib import Path
import tempfile
import time

FILE = 'checkpoint.json'
BACKUP = 'checkpoint.backup.json'


class CheckpointError(ValueError):
    pass


def validate_state(state):
    import product_weight as W
    if not isinstance(state, dict):
        raise CheckpointError('state must be a JSON object; refusing to reset delivery history')
    for key in ('posted', 'processed', 'pending', 'sources', 'assessment_cache', 'price_events', 'publication_history'):
        if key in state and not isinstance(state[key], dict):
            raise CheckpointError('invalid state field: ' + key)
    for value in state.get('sources', {}).values():
        if isinstance(value, dict) and 'discord_cursor' in value:
            import discord_signals
            if not discord_signals.valid_cursor(value['discord_cursor']):
                value.pop('discord_cursor')  # optional cursor: re-read the latest batch, keep delivery facts
    if 'verification_cache' in state:
        import background_verification as V
        try:V.validate(state['verification_cache'])
        except (ValueError,TypeError):
            state['verification_cache']=V.empty()
            print('[VERIFY] invalid optional cache discarded; delivery facts retained')
    if 'tier_b' in state:
        import tier_b
        try:tier_b.validate(state['tier_b'])
        except (ValueError,TypeError) as ex:raise CheckpointError(str(ex)) from ex
    for deal in state.get('pending', {}).values():
        if isinstance(deal,dict):
            try:
                W.validate(deal)
                if isinstance(deal.get('product_meta'),dict): W.validate(deal['product_meta'])
            except ValueError as ex: raise CheckpointError(str(ex)) from ex
    for record in state.get('publication_history', {}).values():
        if (not isinstance(record, dict) or type(record.get('lowest_cents')) is not int or record['lowest_cents'] <= 0
                or not isinstance(record.get('at'), (int, float)) or not math.isfinite(record['at'])
                or not isinstance(record.get('identities', []), list)):
            raise CheckpointError('invalid publication history record')
    for name in ('posted', 'processed'):
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in state.get(name, {}).values()):
            raise CheckpointError('invalid delivery timestamp: ' + name)
    if 'maintenance' in state and not isinstance(state['maintenance'], dict):
        raise CheckpointError('maintenance must be an object')
    if 'review' in state and not isinstance(state['review'], list):
        raise CheckpointError('review must be a list')
    return state


def validate_history(history):
    if not isinstance(history, dict) or any(not isinstance(v, list) for v in history.values()):
        raise CheckpointError('history must contain lists of price observations')
    for values in history.values():
        for sample in values:
            if not isinstance(sample, list) or len(sample) < 3 or not isinstance(sample[0], (int, float)) or not isinstance(sample[1], (int, float)):
                raise CheckpointError('invalid price observation')
            if len(sample) == 3:
                sample.append('legacy')
            if any(isinstance(v, bool) or not math.isfinite(v) for v in sample[:2]):
                raise CheckpointError('invalid numeric price observation')
    return history


def validate_bundle(bundle):
    if not isinstance(bundle, dict) or not isinstance(bundle.get('generation_id'), int) or bundle['generation_id'] < 1:
        raise CheckpointError('invalid checkpoint generation')
    validate_state(bundle.get('state'))
    validate_history(bundle.get('history'))
    return bundle


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w') as file:
            json.dump(value, file, ensure_ascii=False, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as ex:
        raise CheckpointError(f'cannot read {Path(path).name}: {type(ex).__name__}') from ex


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.generation = 0
        self.previous = None

    def load(self):
        primary = self.root / FILE
        if primary.exists() or (self.root / BACKUP).exists():
            errors = []
            for name in (FILE, BACKUP):
                try:
                    bundle = validate_bundle(read_json(self.root / name))
                    self.generation = bundle['generation_id']
                    self.previous = copy.deepcopy(bundle)
                    if name == BACKUP:
                        print('[WARN] recovered atomic checkpoint backup; primary checkpoint is invalid')
                    self.compact_loaded(bundle['state'], bundle['history'])
                    return bundle['state'], bundle['history']
                except CheckpointError as ex:
                    errors.append(str(ex))
            raise CheckpointError('; '.join(errors))
        state_path, history_path = self.root / 'state.json', self.root / 'history.json'
        if state_path.exists():
            state = validate_state(read_json(state_path))
        else:
            legacy = self.root / 'seen.json'
            old = read_json(legacy) if legacy.exists() else {}
            if not isinstance(old, dict):
                raise CheckpointError('invalid legacy delivery state')
            state = {'version': 3, 'processed': {k: v for k, v in old.items() if not k.startswith('k:')},
                     'posted': {}, 'pending': {}, 'sources': {}, 'review': []}
        history = validate_history(read_json(history_path)) if history_path.exists() else {}
        self.compact_loaded(state, history)
        return state, history

    def compact_loaded(self, state, history):
        original = copy.deepcopy(self.previous or {'generation_id': 1, 'state': state, 'history': history})
        if not cache_retention.compact(state):
            return
        if state.get('maintenance', {}).get('compaction_version', 0) < cache_retention.MIGRATION_VERSION:
            # Durable compressed original before replacing any authoritative generation.
            payload = json.dumps(original, ensure_ascii=False, allow_nan=False).encode()
            digest = hashlib.sha256(payload).hexdigest()
            directory = self.root / 'migrations'
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / ('pre-compaction-' + digest + '.json.gz')
            if not target.exists():
                fd, temp = tempfile.mkstemp(dir=directory, suffix='.tmp')
                try:
                    with os.fdopen(fd, 'wb') as stream:
                        with gzip.GzipFile(fileobj=stream, mode='wb', mtime=0) as zipped:
                            zipped.write(payload)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temp, target)
                    dfd = os.open(directory, os.O_RDONLY)
                    try:
                        os.fsync(dfd)
                    finally:
                        os.close(dfd)
                finally:
                    if os.path.exists(temp):
                        os.unlink(temp)
            state.setdefault('maintenance', {}).update(compaction_version=cache_retention.MIGRATION_VERSION, compacted_at=time.time())
        self.save(state, history)

    def save(self, state, history):
        validate_state(state)
        validate_history(history)
        bundle = {'generation_id': self.generation + 1, 'saved_at': time.time(),
                  'state': state, 'history': history}
        # The previous known-good generation is backed up before publishing the next one.
        if self.previous:
            atomic_json(self.root / BACKUP, self.previous)
        atomic_json(self.root / FILE, bundle)
        self.generation += 1
        self.previous = copy.deepcopy(bundle)
        # Compatibility exports are never the authority when checkpoint.json exists.
        atomic_json(self.root / 'state.json', state)
        atomic_json(self.root / 'history.json', history)
