"""Approved production updates; collection mode needs a separate explicit scope."""
import fcntl
from datetime import datetime
import json
import os
import re
import shutil
import stat
import time
import sys
import urllib.request
from pathlib import Path
from production_bundle import MAX_BYTES, bundle_names, unpack
from production_deploy import (PRIVATE, PUBLIC, NAMESPACE, digest, regular, real_directory,
                               expected_routing, load_package, validate_article, atomic_config, verify_public, usage)

ASSETS = 'https://github.com/ComfyLabo/comfylabo-next/releases/download/comfylabo-production-4484/'
COLLECTION_ASSETS = 'https://github.com/ComfyLabo/comfylabo-next/releases/download/comfylabo-production-collection/'
BOOTSTRAP = 'bc9be8f7a04aa98fca7403483d4b2645c02e108d09f0ccaf4e3a0f5a9f3863c1'
# Keep the documented pre-home recovery point as well as the initial release.
HOME_RECOVERY = 'c46674bc09d55203198a743308fc0f536aa154304da535548ba475019aa5b8b4'
RESERVE = 65536


def load_retention_policy(path):
    if path.lstat().st_nlink != 1:
        raise ValueError('Linked retention policy')
    policy = json.loads(regular(path))
    keys = {'storageMiB', 'archiveMiB', 'archiveDays', 'archiveCount'}
    if (not isinstance(policy, dict) or set(policy) != keys or
            any(type(value) is not int or value <= 0 for value in policy.values())):
        raise ValueError('Invalid retention policy')
    return policy


POLICY = load_retention_policy(Path(__file__).with_name('production-retention.json'))
STORAGE_LIMIT = POLICY['storageMiB'] * 1024 * 1024
ARCHIVE_BYTES = POLICY['archiveMiB'] * 1024 * 1024
ARCHIVE_DAYS = POLICY['archiveDays']
ARCHIVE_COUNT = POLICY['archiveCount']


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith('https://'):
            raise ValueError('Non-HTTPS redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'ComfyLabo-production-4484', 'Cache-Control': 'no-cache'})
    with urllib.request.build_opener(HTTPSRedirect()).open(req, timeout=30) as response:
        cap = MAX_BYTES if url.endswith('.zip') else 128
        data = response.read(cap + 1)
    if len(data) > cap:
        raise ValueError(usage('downloadBytes', len(data), cap))
    return data


def valid_version(version):
    return isinstance(version, str) and re.fullmatch('[a-f0-9]{64}', version)


def load_state(private):
    state_file = private / 'automatic-state.json'
    if state_file.is_symlink():
        raise ValueError('Unsafe state file')
    state = json.loads(regular(state_file).decode('utf-8')) if state_file.exists() else {
        'current': BOOTSTRAP, 'previous': None, 'handled': None}
    if (set(state) != {'current', 'previous', 'handled'} or not valid_version(state['current']) or
            any(v is not None and not valid_version(v) for v in [state['previous'], state['handled']])):
        raise ValueError('Invalid production state')
    return state


def save_state(private, state):
    atomic_config(private / 'automatic-state.json', (json.dumps(state) + '\n').encode('ascii'), 0o600, os.getgid())


def load_version(private, version, collection=False, home=False):
    result = load_package(private / 'incoming' / version, collection, home)
    if result[0]['manifestSha256'] != version:
        raise ValueError('Version directory and manifest differ')
    return result


def record(message, private=PRIVATE):
    private = Path(private)
    real_directory(private)
    if regular(private / '.comfylabo-production-4484').strip() != b'comfylabo-production-4484':
        raise ValueError('Unmanaged log directory')
    log, previous = private / 'automatic.log', private / 'automatic.log.1'
    for file in [log, previous]:
        if file.is_symlink() or (file.exists() and not file.is_file()):
            raise ValueError('Unsafe log file')
    line = (datetime.utcnow().isoformat() + 'Z ' + message[:1000] + '\n').encode('utf-8')
    if log.exists() and log.stat().st_size + len(line) > 65536:
        os.replace(str(log), str(previous))
    with os.fdopen(os.open(str(log), os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600), 'ab') as output:
        output.write(line)


def check_roots(private, public):
    for directory in [private, private / 'incoming', public, public / NAMESPACE]:
        real_directory(directory)
        if (private == PRIVATE or public == PUBLIC) and directory.resolve() != directory:
            raise ValueError('Unsafe production path')
    if regular(private / '.comfylabo-production-4484').strip() != b'comfylabo-production-4484':
        raise ValueError('Unmanaged production root')


def storage_bytes(private, public):
    total = 0
    for root in [private, public / NAMESPACE]:
        for entry in root.rglob('*'):
            if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
                raise ValueError('Unexpected storage entry')
            if entry.is_file():
                total += entry.stat().st_size
    return total


def inventory(root):
    """Take a complete, link-free inventory before reading a package or moving it."""
    real_directory(root)
    result = {}
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Unexpected release entry')
        result[str(path.relative_to(root))] = [info.st_size, digest(regular(path))]
    return result


def verified_pair(received, live, version):
    a, b = inventory(received), inventory(live)
    plan, files, _, _, _ = load_package(received, True, True)
    controls = {'manifest.json', 'before.htaccess', 'after.htaccess', 'plan.json'}
    if (plan['manifestSha256'] != version or set(a) != set(files) | controls or
            set(b) != set(files) or any(b[name][1] != digest(data) for name, data in files.items())):
        raise ValueError('Release pair mismatch: ' + version)
    return {'private': a, 'public': b}


def pair_bytes(pair):
    return sum(size for part in pair.values() for size, _ in part.values())


def archive_root(private):
    # The manual archive and all other backups are outside this managed subtree.
    root = private.parent / 'comfylabo-next-retained-archive' / 'automatic'
    for folder in (root.parent, root):
        if folder.exists() or folder.is_symlink():
            real_directory(folder)
            info = folder.stat()
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('Unsafe archive permissions')
    return root


def successful_versions(private):
    # Never infer success from a staged directory or a ZIP checksum.
    versions = {}
    for log in (private / 'automatic.log.1', private / 'automatic.log'):
        if log.exists() or log.is_symlink():
            for line in regular(log).decode('utf-8').splitlines():
                match = re.match(r'^([^ ]+) Production article updated: ([a-f0-9]{64})(?: |$)', line)
                if match:
                    versions[match[2]] = match[1]
    return sorted(versions, key=versions.get)


def move_pair(root, version, paths, pair, now):
    dest = root / version
    if any(path.stat().st_dev != root.parent.parent.stat().st_dev for path in paths):
        raise ValueError('Archive must be on the same filesystem')
    root.parent.mkdir(mode=0o700, exist_ok=True)
    root.mkdir(mode=0o700, exist_ok=True)
    dest.mkdir(mode=0o700)
    moved = []
    try:
        for name, source in zip(('private', 'public'), paths):
            target = dest / name
            source.rename(target)
            moved.append((source, target))
        if verified_pair(dest / 'private', dest / 'public', version) != pair:
            raise ValueError('Archive verification failed')
        receipt = {'version': version, 'at': now, 'files': pair}
        atomic_config(dest / 'receipt.json', json.dumps(receipt).encode('ascii'), 0o600, os.getgid())
    except BaseException:
        for source, target in reversed(moved):
            if source.exists() or source.is_symlink():
                raise ValueError('Archive restore conflict')
            target.rename(source)
        if verified_pair(*paths, version) != pair:
            raise ValueError('Archive restore failed')
        dest.rmdir()
        raise


def expired_archives(root, protected, planned, now):
    entries = []
    if root.exists():
        for dest in root.iterdir():
            real_directory(dest)
            if not valid_version(dest.name) or set(p.name for p in dest.iterdir()) != {'private', 'public', 'receipt.json'}:
                raise ValueError('Unmanaged archive entry')
            receipt_path = dest / 'receipt.json'
            if receipt_path.lstat().st_nlink != 1:
                raise ValueError('Linked archive receipt')
            raw = regular(receipt_path)
            receipt = json.loads(raw)
            if (receipt['version'] != dest.name or type(receipt['at']) is not int or
                    not 0 < receipt['at'] <= now or dest.name in protected):
                raise ValueError('Invalid archive receipt or protected version')
            entries.append((receipt['at'], dest.name, pair_bytes(receipt['files']) + len(raw), receipt['files']))
    for version, pair in planned:
        raw = json.dumps({'version': version, 'at': now, 'files': pair}).encode('ascii')
        entries.append((now, version, pair_bytes(pair) + len(raw), pair))
    entries.sort(key=lambda row: row[0])
    total = sum(row[2] for row in entries)
    remove = []
    for index, (at, version, size, pair) in enumerate(entries):
        if (now - at < ARCHIVE_DAYS * 86400 and len(entries) - index <= ARCHIVE_COUNT
                and total <= ARCHIVE_BYTES):
            break
        remove.append((version, pair))
        total -= size
    return remove


def remove_archive(root, version, pair):
    dest = root / version
    if verified_pair(dest / 'private', dest / 'public', version) != pair:
        raise ValueError('Archive changed before expiration')
    # Only the verified files and receipt are eligible, never arbitrary directory trees.
    for part, files in pair.items():
        base = dest / part
        for name in files:
            (base / name).unlink()
        for path in sorted(base.rglob('*'), reverse=True):
            path.rmdir()
        base.rmdir()
    (dest / 'receipt.json').unlink()
    dest.rmdir()


def retention(private, public, state, candidate=None, required=None, dry_run=False, idle=False):
    """Called under the production lock. Preflight only moves enough to fit the candidate."""
    root = archive_root(private)
    if idle and not root.exists():
        return
    now = int(time.time())
    protected = {BOOTSTRAP, HOME_RECOVERY, state['current'], state['previous'], candidate} - {None}
    before = regular(public / '.htaccess')
    if load_state(private) != state or load_version(private, state['current'], True, True)[3] != before:
        raise ValueError('Production state changed during retention')
    used = storage_bytes(private, public)
    planned = []
    if not idle:
        for version in successful_versions(private):
            if required is not None and used + required <= STORAGE_LIMIT:
                break
            if version in protected or version.encode('ascii') in before:
                continue
            paths = (private / 'incoming' / version, public / NAMESPACE / version)
            if not any(p.exists() or p.is_symlink() for p in paths):
                continue
            pair = verified_pair(*paths, version)
            planned.append((version, pair))
            used -= pair_bytes(pair)
    if required is not None and used + required > STORAGE_LIMIT:
        raise ValueError('Production storage limit reached; keeping current release')
    remove = expired_archives(root, protected, planned, now)
    if planned or remove or dry_run:
        if any(v.encode('ascii') in before for v, _ in remove):
            raise ValueError('An archived release is referenced by active routing')
        for version in protected - {candidate}:
            if version == HOME_RECOVERY and not (private / 'incoming' / version).exists():
                continue
            verified_pair(private / 'incoming' / version, public / NAMESPACE / version, version)
        for version, pair in remove:
            if (root / version).exists() and verified_pair(root / version / 'private', root / version / 'public', version) != pair:
                raise ValueError('Archive changed before expiration')
    if not dry_run:
        if load_state(private) != state or regular(public / '.htaccess') != before:
            raise ValueError('Production state changed during retention')
        for version, pair in planned:
            paths = (private / 'incoming' / version, public / NAMESPACE / version)
            move_pair(root, version, paths, pair, now)
            record('Archived release: ' + version, private)
        for version, pair in remove:
            remove_archive(root, version, pair)
            record('Expired archive: ' + version, private)
    return {'protected': sorted(protected), 'archive': [v for v, _ in planned],
            'expire': [v for v, _ in remove], 'activeBytesAfter': used,
            'archivedBytes': sum(pair_bytes(pair) for _, pair in planned),
            'expiredBytes': sum(pair_bytes(pair) for _, pair in remove)}


def dry_run_retention(private=PRIVATE, public=PUBLIC):
    private, public = Path(private), Path(public)
    check_roots(private, public)
    lock = private / '.automatic.lock'
    if lock.is_symlink() or not lock.is_file() or lock.stat().st_nlink != 1:
        raise ValueError('Unsafe lock')
    with lock.open('rb') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return retention(private, public, load_state(private), dry_run=True)


def prepared_package(files, original, collection=False, home=False):
    manifest = validate_article(files, collection, home)
    if manifest['version'] != (5 if home else (4 if collection else 3)):
        raise ValueError('Incoming format differs from the approved scope')
    version = digest(files['manifest.json'])
    directory = NAMESPACE + '/' + version
    names = manifest['files']
    after, routes, legacy = expected_routing(original, names, directory, manifest)
    plan = {'version': 1, 'kind': 'production-routing-plan', 'target': manifest['target'],
            'postId': manifest['postId'], 'revision': manifest['revision'], 'directory': directory,
            'routes': routes, 'manifestSha256': version, 'beforeSha256': digest(original), 'afterSha256': digest(after)}
    package = dict(files)
    package.update({'before.htaccess': original, 'after.htaccess': after,
                    'plan.json': (json.dumps(plan) + '\n').encode('ascii')})
    return version, plan, package


def install_update(private, public, state, files, verify, collection=False, home=False):
    current_plan, current_files, original, before, legacy = load_version(private, state['current'], collection, home)
    config = public / '.htaccess'
    if regular(config) != before:
        raise ValueError('Production settings changed; inspect before updating')
    version, plan, package = prepared_package(files, original, collection, home)
    if collection:
        from production_collection import preserve_articles
        previous_manifest = json.loads(regular(private / 'incoming' / state['current'] / 'manifest.json').decode('utf-8'))
        preserve_articles(previous_manifest, json.loads(files['manifest.json'].decode('utf-8')))
    if version == state['current']:
        return 'No content change'
    # Route aliases are counted conservatively, even when they share a file.
    required = sum(len(b) for b in package.values()) + sum(len(files[r['file']]) for r in plan['routes'])
    incoming = private / 'incoming' / version
    target = public / plan['directory']
    if incoming.exists() or incoming.is_symlink() or target.exists() or target.is_symlink():
        raise ValueError('Version already exists; inspect before retrying')
    required += RESERVE
    if min(shutil.disk_usage(private).free, shutil.disk_usage(public).free) < required:
        raise ValueError('Insufficient filesystem space; keeping current release')
    used = storage_bytes(private, public)
    if collection:
        record(' '.join([usage('activeBytes', used, STORAGE_LIMIT), 'freeBytes=' + str(STORAGE_LIMIT - used),
                         usage('projectedBytes', used + required, STORAGE_LIMIT)]), private)
    if used + required > STORAGE_LIMIT:
        retention(private, public, state, candidate=version, required=required)
        if storage_bytes(private, public) + required > STORAGE_LIMIT:
            raise ValueError('Production storage limit reached; keeping current release')
    incoming.mkdir(mode=0o700)
    for name, data in package.items():
        (incoming / name).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        (incoming / name).write_bytes(data)
        (incoming / name).chmod(0o600)
    load_package(incoming, collection, home)
    target.mkdir(mode=0o755)
    for name in files:
        if name == 'manifest.json':
            continue
        (target / name).parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        (target / name).write_bytes(files[name])
        (target / name).chmod(0o644)
        if regular(target / name) != files[name]:
            raise ValueError('Public copy mismatch')
    if regular(config) != before:
        raise ValueError('Production settings changed during staging')
    info = config.stat()
    atomic_config(config, package['after.htaccess'], info.st_mode & 0o777, info.st_gid)
    try:
        verify(plan, {r['file']: files[r['file']] for r in plan['routes']})
        if regular(config) != package['after.htaccess']:
            raise ValueError('Production settings changed during verification')
        save_state(private, {'current': version, 'previous': state['current'], 'handled': state['handled']})
    except Exception:
        if regular(config) == package['after.htaccess']:
            atomic_config(config, before, info.st_mode & 0o777, info.st_gid)
        raise
    result = 'Production article updated: ' + version
    # A housekeeping failure after HTTPS verification must not undo a successful switch.
    try:
        record(result, private)
        retention(private, public, {'current': version, 'previous': state['current'], 'handled': state['handled']})
        if collection:
            active = storage_bytes(private, public)
            archive = archive_root(private)
            archived = sum(size for size, _ in inventory(archive).values()) if archive.exists() else 0
            record(' '.join([usage('activeBytes', active, STORAGE_LIMIT),
                             'freeBytes=' + str(STORAGE_LIMIT - active),
                             usage('archiveBytes', archived, ARCHIVE_BYTES)]), private)
    except Exception as error:
        try:
            record('Published; retention stopped: ' + str(error), private)
        except (OSError, ValueError):
            pass
    return result


def apply(private=PRIVATE, public=PUBLIC, fetch=download, verify=verify_public, collection=False, home=False):
    private, public = Path(private), Path(public)
    check_roots(private, public)
    lock_file = private / '.automatic.lock'
    if lock_file.is_symlink() or (lock_file.exists() and lock_file.stat().st_nlink != 1):
        raise ValueError('Unsafe lock')
    with os.fdopen(os.open(str(lock_file), os.O_CREAT | os.O_RDWR, 0o600), 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'Another production operation is running'
        state = load_state(private)
        plan, files, original, current, legacy = load_version(private, state['current'], collection, home)
        if regular(public / '.htaccess') != current:
            raise ValueError('Production settings changed; refusing overwrite')
        assets = COLLECTION_ASSETS if collection else ASSETS
        zip_name, checksum_name = bundle_names(collection)
        checksum = fetch(assets + checksum_name).decode('ascii').strip()
        if not valid_version(checksum):
            raise ValueError('Invalid archive digest')
        if checksum == state['handled']:
            retention(private, public, state, idle=True)
            return 'No new production release'
        data = fetch(assets + zip_name)
        if digest(data) != checksum:
            raise ValueError('Archive checksum mismatch')
        incoming = unpack(data, collection, home)
        if collection:
            from production_collection import MAX_ARTICLES
            post_count = len(json.loads(incoming['manifest.json'])['posts'])
            record(' '.join([usage('zipBytes', len(data), MAX_BYTES),
                             usage('expandedBytes', sum(map(len, incoming.values())), MAX_BYTES),
                             usage('articles', post_count, MAX_ARTICLES)]), private)
        # Do not reapply a failed version or undo a manual rollback every two minutes.
        state['handled'] = checksum
        save_state(private, state)
        return install_update(private, public, state, incoming, verify, collection, home)


def rollback(private=PRIVATE, public=PUBLIC, verify=verify_public, collection=False, home=False, version=None):
    private, public = Path(private), Path(public)
    check_roots(private, public)
    lock_file = private / '.automatic.lock'
    if lock_file.is_symlink() or (lock_file.exists() and lock_file.stat().st_nlink != 1):
        raise ValueError('Unsafe lock')
    with os.fdopen(os.open(str(lock_file), os.O_CREAT | os.O_RDWR, 0o600), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = load_state(private)
        target = version if version is not None else state['previous']
        if not valid_version(target) or target == state['current']:
            raise ValueError('No previous automatic release')
        current = load_version(private, state['current'], collection, home)[3]
        plan, files, original, previous, legacy = load_version(private, target, collection, home)
        config = public / '.htaccess'
        if regular(config) != current:
            raise ValueError('Production settings changed; refusing recovery')
        for name, data in files.items():
            if regular(public / plan['directory'] / name) != data:
                raise ValueError('Recovery content changed')
        info = config.stat()
        atomic_config(config, previous, info.st_mode & 0o777, info.st_gid)
        try:
            verify(plan, files)
            if regular(config) != previous:
                raise ValueError('Concurrent production change')
            save_state(private, {'current':target, 'previous':state['current'], 'handled':state['handled']})
        except Exception:
            if regular(config) == previous:
                atomic_config(config, current, info.st_mode & 0o777, info.st_gid)
            raise
        return 'Previous production article restored'


if __name__ == '__main__':
    if sys.argv[1:] == ['--dry-run']:
        print(json.dumps(dry_run_retention()))
        sys.exit(0)
    try:
        if sys.argv[1:2] == ['rollback'] and len(sys.argv) in (2, 3):
            scope = os.environ.get('COMFYLABO_PRODUCTION_APPROVED')
            if scope not in ('obsidian-4484', 'new-articles', 'new-articles-home'):
                raise ValueError('Explicit recovery approval required')
            result = rollback(collection=scope != 'obsidian-4484', home=scope == 'new-articles-home',
                              version=sys.argv[2] if len(sys.argv) == 3 else None)
        elif not sys.argv[1:] and os.environ.get('COMFYLABO_PRODUCTION_AUTO_DEPLOY') in ('obsidian-4484', 'new-articles', 'new-articles-home'):
            scope = os.environ['COMFYLABO_PRODUCTION_AUTO_DEPLOY']
            result = apply(collection=scope != 'obsidian-4484', home=scope == 'new-articles-home')
        else:
            raise ValueError('Production automation is disabled')
        if not result.startswith(('No ', 'Another ', 'Production article updated:')):
            record(result)
        print(result)
    except Exception as error:
        message = 'Production operation failed. Inspect settings, state, and retained versions before retrying.'
        if (os.environ.get('COMFYLABO_PRODUCTION_AUTO_DEPLOY') in ('obsidian-4484', 'new-articles', 'new-articles-home') or
                os.environ.get('COMFYLABO_PRODUCTION_APPROVED') in ('obsidian-4484', 'new-articles', 'new-articles-home')):
            try:
                record(message + ' ' + str(error))
            except Exception:
                pass
        sys.exit(message)
