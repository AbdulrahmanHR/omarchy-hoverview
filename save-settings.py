#!/usr/bin/env python3
"""Hoverview's only writer: merges a patch into settings.json.

Usage: python3 -I save-settings.py SETTINGS_PATH SEED_JSON PATCH_JSON

SETTINGS_PATH is <config dir>/hoverview/settings.json. The config dir, the
hoverview folder and settings.json must not be symlinks: the folders are
opened without following links and every later step goes through those open
folder handles, so a path swapped for a link afterwards changes nothing.

Under one lock shared by every Hoverview instance, the script reads
settings.json, merges the patch into it and stages the result on a file that
keeps the original's owner, mode, xattrs and ACL. The commit is one atomic
step, not a check followed by a rename:

* existing file: renameat2(RENAME_EXCHANGE) swaps the staged file and
  settings.json. The displaced file, now at the staged name, is then hashed.
  If it is the file that was read (same inode, same sha256, and the same
  owner, mode, xattrs and ACL the staged file copied from it) the save is
  committed and the displaced file becomes settings.json.previous (never
  unlinked at once: an editor may still be writing into that inode; the
  generation it replaces is deleted only if the kernel shows nothing has it
  open or mapped and it still matches the recorded inode, size, mtime and
  sha256, else kept as settings.json.displaced-<time>). Otherwise the swap is undone and
  the save refused, so a file written by someone else is never lost.
* leftovers: a crash can leave the staged name holding the only copy of a
  concurrent save, so the next run never deletes such a file. It renames it
  to settings.json.recovered-<time> (no clobbering) and reports it.
* absent file: renameat2(RENAME_NOREPLACE) creates it, failing if anything
  appeared meanwhile.

Without renameat2 (or a filesystem that supports the exchange) nothing is
written. Residual window: a writer that already had the old file open and
writes into it in place after the swap is not seen (its write goes to the
displaced file).

Exit codes: 0 saved or nothing to do; 4 settings.json is unreadable or not a
JSON object; 5 could not write; 6 saved file failed the read-back; 7 the lock
was held too long; 8 unusable lock file; 9 settings.json changed meanwhile;
10 owner, mode, xattrs or ACL could not be kept; 11 a link in the path;
15 a settings file is larger than 1 MiB;
13 no atomic exchange available; 14 the settings folder is not yours.
"""
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import secrets
import signal
import stat
import sys
import time

RENAME_NOREPLACE = 1
RENAME_EXCHANGE = 2
STAGE_PREFIX = ".hv-stage-"
CLAIM_PREFIX = ".hv-claim-"
LOCK_WAIT_SECONDS = 10
# No settings file read here may exceed this; the real one is a few hundred bytes
MAX_BYTES = 1 << 20
PREVIOUS = "settings.json.previous"
META = ".settings.previous.meta"
META_TMP_PREFIX = ".hv-metatmp-"

O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
O_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class Refuse(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


class Settled(Refuse):
    """A refusal raised after the swap, with the staged name already dealt with."""


def open_dir(path, dir_fd=None):
    """Open a folder without following a link in its last component."""
    try:
        return os.open(path, O_DIR, dir_fd=dir_fd)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Refuse(11, "%s is a link; Hoverview won't write through it" % path)
        raise


def open_settings_dir(settings_path):
    """Return a handle on the hoverview folder, creating it (0700) if absent."""
    folder = os.path.dirname(settings_path)
    base = os.path.dirname(folder)
    leaf = os.path.basename(folder)
    try:
        bfd = open_dir(base)
    except FileNotFoundError:
        os.makedirs(base, mode=0o700, exist_ok=True)
        bfd = open_dir(base)
    try:
        try:
            hfd = open_dir(leaf, bfd)
        except FileNotFoundError:
            try:
                os.mkdir(leaf, 0o700, dir_fd=bfd)
            except FileExistsError:
                pass
            hfd = open_dir(leaf, bfd)
    finally:
        os.close(bfd)
    if os.fstat(hfd).st_uid != os.geteuid():
        os.close(hfd)
        raise Refuse(14, "%s is not owned by you" % folder)
    return hfd


def runtime_dir():
    """$XDG_RUNTIME_DIR as a handle, only if it is a private folder of ours."""
    path = os.environ.get("XDG_RUNTIME_DIR")
    if not path or not os.path.isabs(path):
        return None
    try:
        fd = os.open(path, O_DIR)
    except OSError:
        return None
    st = os.fstat(fd)
    if st.st_uid != os.geteuid() or st.st_mode & 0o022:
        os.close(fd)
        return None
    return fd


def take_lock(hfd):
    """Exclusive lock shared by every Hoverview instance of this user.

    It lives in $XDG_RUNTIME_DIR when that is a private folder of ours, else
    inside the settings folder. Never in a shared folder like /tmp. The file
    is opened without following a link or blocking on a FIFO, and must be a
    regular file owned by us."""
    rfd = runtime_dir()
    where, name = (rfd, "hoverview-settings.lock") if rfd is not None else (hfd, ".settings.lock")
    try:
        try:
            lfd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                          0o600, dir_fd=where)
        except OSError as e:
            raise Refuse(8, "Cannot open the lock file (%s)" % os.strerror(e.errno))
    finally:
        if rfd is not None:
            os.close(rfd)
    try:
        st = os.fstat(lfd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
            raise Refuse(8, "The lock file is not a regular file of yours")
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lfd
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EINTR):
                    raise Refuse(8, "Cannot lock the lock file (%s)" % os.strerror(e.errno))
            if time.monotonic() >= deadline:
                raise Refuse(7, "Another save is in progress")
            time.sleep(0.05)
    except BaseException:
        os.close(lfd)
        raise


_renameat2 = None


def renameat2(dir_fd, old, new, flags):
    global _renameat2
    if _renameat2 is None:
        try:
            fn = ctypes.CDLL(None, use_errno=True).renameat2
        except (AttributeError, OSError):
            raise Refuse(13, "Cannot save safely: this system has no atomic rename-exchange")
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        _renameat2 = fn
    if _renameat2(dir_fd, os.fsencode(old), dir_fd, os.fsencode(new), flags) != 0:
        err = ctypes.get_errno()
        if err in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise Refuse(13, "Cannot save safely: the settings folder's filesystem has no atomic rename-exchange")
        raise OSError(err, os.strerror(err))


def read_regular(fd):
    """Read a regular file of at most MAX_BYTES, never more than MAX_BYTES + 1 bytes."""
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        raise Refuse(4, "settings.json is not a regular file")
    if st.st_size > MAX_BYTES:
        raise Refuse(15, "settings.json is larger than 1 MiB, nothing changed")
    chunks = []
    total = 0
    while total <= MAX_BYTES:
        chunk = os.read(fd, MAX_BYTES + 1 - total)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > MAX_BYTES:
        raise Refuse(15, "settings.json is larger than 1 MiB, nothing changed")
    return st, b"".join(chunks)


def parse_object(data):
    try:
        obj = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        obj = None
    if not isinstance(obj, dict):
        raise Refuse(4, "settings.json is not a JSON object")
    return obj


def kept_xattrs(fd):
    out = {}
    for n in os.listxattr(fd):
        if n.startswith("user.") or n.startswith("system.posix_acl"):
            out[n] = os.getxattr(fd, n)
    return out


def access_of(fd):
    """Who may use the file: owner, group, mode and the kept xattrs (ACL)."""
    st = os.fstat(fd)
    return (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), kept_xattrs(fd))


def copy_metadata(src, dst):
    """Give dst the owner, mode, xattrs and ACL of src, or refuse."""
    st = os.fstat(src)
    try:
        have = set(os.listxattr(dst))
        want = set(os.listxattr(src))
        # Whatever the folder's default ACL gave the new file goes first
        for n in have - want:
            try:
                os.removexattr(dst, n)
            except OSError:
                if n.startswith("user.") or n.startswith("system.posix_acl"):
                    raise
        for n in want:
            try:
                os.setxattr(dst, n, os.getxattr(src, n))
            except OSError:
                if n.startswith("user.") or n.startswith("system.posix_acl"):
                    raise
        os.fchown(dst, st.st_uid, st.st_gid)
        os.fchmod(dst, stat.S_IMODE(st.st_mode))
        ds = os.fstat(dst)
        same = (ds.st_uid, ds.st_gid, ds.st_mode) == (st.st_uid, st.st_gid, st.st_mode)
        if not same or kept_xattrs(dst) != kept_xattrs(src):
            raise OSError(errno.EPERM, "metadata differs")
    except OSError:
        raise Refuse(10, "Could not keep settings.json's owner, mode or ACL, nothing changed")


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]
    os.fsync(fd)


def same_file(a, b):
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def claim(hfd, name):
    """Rename `name` to a private name nobody else knows, or None if gone.

    Every destructive step below acts on a claimed name, never on a name
    another writer may swap under us between a check and the unlink."""
    private = CLAIM_PREFIX + secrets.token_hex(6)
    try:
        os.rename(name, private, src_dir_fd=hfd, dst_dir_fd=hfd)
    except FileNotFoundError:
        return None
    return private


def keep(hfd, private, label="displaced"):
    """Give a claimed file a lasting name, never replacing anything."""
    stamp = int(time.time())
    for i in range(1000):
        target = "settings.json.%s-%d%s" % (label, stamp, "" if i == 0 else "-%d" % i)
        try:
            os.link(private, target, src_dir_fd=hfd, dst_dir_fd=hfd, follow_symlinks=False)
        except FileExistsError:
            continue
        except OSError:
            break
        unlink_quiet(private, hfd)
        return target
    return private


def unlink_quiet(name, hfd):
    try:
        os.unlink(name, dir_fd=hfd)
    except OSError:
        pass


def is_expected(hfd, private, expect, sha):
    """Is the claimed file exactly the one we expect (inode, and content if known)?"""
    try:
        fd = os.open(private, O_READ, dir_fd=hfd)
    except OSError:
        return False
    try:
        st, data = read_regular(fd)
        return same_file(st, expect) and (sha is None or hashlib.sha256(data).hexdigest() == sha)
    except (OSError, Refuse):
        return False
    finally:
        os.close(fd)


def discard(hfd, name, expect, sha=None):
    """Delete the file at `name` only if it is exactly `expect` (inode and, when
    given, sha256). Anything else is kept under settings.json.displaced-<time>.
    Returns the kept name, or None when the file was deleted or already gone."""
    private = claim(hfd, name)
    if private is None:
        return None
    if is_expected(hfd, private, expect, sha):
        unlink_quiet(private, hfd)
        return None
    return keep(hfd, private)


RECOVERED = []
KEPT_BUSY = []


def recover_leftovers(hfd):
    """Keep, never delete, the staged files an interrupted save left behind.

    After a crash between the exchange and its check, the staged name can hold
    the only copy of a concurrent writer's save, and nothing on disk says which
    version it is. So every leftover is renamed (no clobbering) to
    settings.json.recovered-<time> and reported; the user decides. Only plain
    files of ours are touched; links, folders and FIFOs are left where they are."""
    for entry in sorted(os.listdir(hfd)):
        if entry.startswith(META_TMP_PREFIX):
            # Our own bookkeeping, no user data: a small plain file of ours may go
            try:
                st = os.stat(entry, dir_fd=hfd, follow_symlinks=False)
                if stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and st.st_size < 4096:
                    os.unlink(entry, dir_fd=hfd)
            except OSError:
                pass
            continue
        if not entry.startswith((STAGE_PREFIX, CLAIM_PREFIX)):
            continue
        try:
            st = os.stat(entry, dir_fd=hfd, follow_symlinks=False)
        except OSError:
            continue
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()):
            continue
        private = claim(hfd, entry)
        if private is not None:
            RECOVERED.append(keep(hfd, private, "recovered"))


def lease_free(fd):
    """Ask the kernel whether this open file is the only open or mapped
    reference to its inode, by taking a write lease: it is refused while any
    process, of any user, has the inode open or mapped. Returns True (free,
    lease held until the fd is closed), False (in use) or None (unsupported).
    There is deliberately no fallback: without lease support nothing that may
    have a writer is ever deleted."""
    try:
        fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
    except OSError as e:
        return False if e.errno in (errno.EAGAIN, errno.EBUSY) else None
    return True


def retire(hfd, private, matches):
    """Delete a claimed file only if (1) the kernel confirms nothing else has it
    open or mapped and (2) `matches(fd, stat)` still proves, with the lease
    held, that it holds exactly what we expect. Otherwise keep it as
    settings.json.displaced-<time>. The unlink happens while the lease is held.
    Returns the kept name or None."""
    try:
        fd = os.open(private, O_READ, dir_fd=hfd)
    except OSError:
        return keep(hfd, private)
    try:
        st = os.fstat(fd)
        if stat.S_ISREG(st.st_mode) and lease_free(fd) is True and matches(fd, st):
            unlink_quiet(private, hfd)
            return None
    except (OSError, Refuse):
        pass
    finally:
        os.close(fd)
    return keep(hfd, private)


def snapshot(fd):
    """Identity of an open regular file: inode, size, mtime and sha256."""
    st, data = read_regular(fd)
    return {"dev": st.st_dev, "ino": st.st_ino, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
            "sha256": hashlib.sha256(data).hexdigest()}


def write_meta(hfd, record):
    """Record the identity of settings.json.previous, durably (exclusive temp
    file, fsync, rename, fsync of the folder)."""
    tmp = META_TMP_PREFIX + secrets.token_hex(6)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=hfd)
    try:
        write_all(fd, json.dumps(record).encode("utf-8"))
    finally:
        os.close(fd)
    os.rename(tmp, META, src_dir_fd=hfd, dst_dir_fd=hfd)
    os.fsync(hfd)


def read_meta(hfd):
    """The recorded identity of settings.json.previous, or None if the record is
    missing, unreadable or malformed."""
    try:
        fd = os.open(META, O_READ, dir_fd=hfd)
    except OSError:
        return None
    try:
        st, data = read_regular(fd)
        if st.st_size > 4096:
            return None
        rec = json.loads(data.decode("utf-8"))
        ok = isinstance(rec, dict) and all(isinstance(rec.get(k), int) and not isinstance(rec.get(k), bool)
                                           for k in ("dev", "ino", "size", "mtime_ns")) \
            and isinstance(rec.get("sha256"), str)
        return rec if ok else None
    except (OSError, Refuse, ValueError, RecursionError):
        return None
    finally:
        os.close(fd)


def rotate_previous(hfd, stage, read_stat, rev):
    """After a committed save, give the displaced file a lasting name instead of
    deleting it, so an editor still writing into that inode keeps a filename.

    The displaced file becomes settings.json.previous (one generation) and its
    identity (inode, size, mtime, sha256) is recorded in a sidecar. The
    generation it replaces is deleted only if nothing has it open or mapped
    (kernel lease) and it is byte for byte what the record says; a missing,
    malformed or mismatched record, or changed content, means it holds edits
    made after it was replaced, and it is kept as settings.json.displaced-<time>.
    Returns the name of a file kept for the user, or None."""
    kept = None
    old = claim(hfd, PREVIOUS)
    if old is not None:
        record = read_meta(hfd)

        def unchanged(fd, st):
            if record is None or (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != \
                    (record["dev"], record["ino"], record["size"], record["mtime_ns"]):
                return False
            return snapshot(fd)["sha256"] == record["sha256"]
        kept = retire(hfd, old, unchanged)
    unlink_quiet(META, hfd)
    private = claim(hfd, stage)
    if private is None:
        return kept
    try:
        fd = os.open(private, O_READ, dir_fd=hfd)
        try:
            snap = snapshot(fd)
        finally:
            os.close(fd)
    except (OSError, Refuse):
        return keep(hfd, private)
    if (snap["dev"], snap["ino"]) != (read_stat.st_dev, read_stat.st_ino) or snap["sha256"] != rev:
        return keep(hfd, private)
    try:
        os.link(private, PREVIOUS, src_dir_fd=hfd, dst_dir_fd=hfd, follow_symlinks=False)
    except OSError:
        return keep(hfd, private)
    unlink_quiet(private, hfd)
    # A crash before this record exists leaves .previous without one: kept next time
    write_meta(hfd, snap)
    return kept


def undo_exchange(hfd, name, stage, staged_stat, staged_sha, displaced_stat, displaced_sha, fds):
    """Undo our swap after finding that settings.json changed meanwhile.

    Swaps back, then looks at what the swap returned to the staged name: it
    is deleted only if it is exactly our staged file. If another writer saved
    between our check and the swap, its file is kept (and put back in place
    when the file we displaced is still what is live), never deleted.
    Returns the name of a kept file, or None."""
    try:
        renameat2(hfd, stage, name, RENAME_EXCHANGE)
    except (OSError, Refuse):
        # Nothing was swapped back: the displaced file still sits at `stage`.
        # Put it back if the name is free, else keep it.
        try:
            renameat2(hfd, stage, name, RENAME_NOREPLACE)
            return None
        except (OSError, Refuse):
            return keep(hfd, claim(hfd, stage) or stage)
    private = claim(hfd, stage)
    if private is None:
        return None
    if is_expected(hfd, private, staged_stat, staged_sha):
        # Our staged file was live for a moment; keep it if anyone has it open.
        # Our own handle on it must be closed first or it would count as one.
        if fds[0] is not None:
            os.close(fds[0])
            fds[0] = None
        def ours(fd, st):
            return same_file(st, staged_stat) and snapshot(fd)["sha256"] == staged_sha
        return retire(hfd, private, ours)
    # Someone else's file came back: its edit must survive.
    # If the file we displaced is still the live one, swap theirs back in.
    try:
        live = os.stat(name, dir_fd=hfd, follow_symlinks=False)
        if displaced_stat is not None and same_file(live, displaced_stat):
            renameat2(hfd, private, name, RENAME_EXCHANGE)
            # `private` now holds the older displaced file: keep it, since
            # that content was never saved elsewhere
            return keep(hfd, private)
    except (OSError, Refuse):
        pass
    return keep(hfd, private)


def commit_exchange(hfd, name, stage, fds, staged_sha, read_stat, rev, staged_access):
    """Swap the staged file in, then prove what was displaced was what we read,
    with the owner, mode and ACL the staged file copied from it."""
    staged_stat = os.fstat(fds[0])
    try:
        renameat2(hfd, stage, name, RENAME_EXCHANGE)
    except FileNotFoundError:
        raise Refuse(9, "settings.json changed meanwhile, try again")
    except OSError as e:
        raise Refuse(5, "Could not save settings.json (%s)" % os.strerror(e.errno))
    # settings.json is now the new content; `stage` holds what was displaced
    displaced_stat = None
    displaced_ok = False
    try:
        dfd = os.open(stage, O_READ, dir_fd=hfd)
        try:
            displaced_stat, ddata = read_regular(dfd)
            displaced_sha = hashlib.sha256(ddata).hexdigest()
            same_content = same_file(displaced_stat, read_stat) and displaced_sha == rev
            # A chmod or setfacl on the old file after staging would be undone
            # by committing the stale copy, so that counts as a change too
            access_changed = same_content and access_of(dfd) != staged_access
            displaced_ok = same_content and not access_changed
        finally:
            os.close(dfd)
    except (OSError, Refuse):
        displaced_ok = False
        displaced_sha = None
        access_changed = False
    changed = "settings.json's permissions changed meanwhile, try again" if access_changed \
        else "settings.json changed meanwhile, try again"
    if displaced_ok:
        # Never unlinked here: an editor may still be writing into this inode
        try:
            kept = rotate_previous(hfd, stage, read_stat, rev)
        except OSError:
            kept = None
        if kept:
            KEPT_BUSY.append(kept)
        return
    # Someone else changed settings.json between our read and the swap
    try:
        live = os.stat(name, dir_fd=hfd, follow_symlinks=False)
        ours = same_file(live, staged_stat)
    except OSError:
        ours = False
    if ours:
        kept = undo_exchange(hfd, name, stage, staged_stat, staged_sha, displaced_stat, displaced_sha, fds)
        if kept:
            raise Settled(9, "%s (the other version is kept as %s)" % (changed, kept))
        raise Settled(9, changed)
    # A third writer replaced our file in the meantime: leave theirs alone and
    # keep the file we displaced rather than deleting it
    private = claim(hfd, stage)
    kept = keep(hfd, private) if private else stage
    raise Settled(9, "settings.json changed meanwhile, try again (the previous file is kept as %s)" % kept)


def save(settings_path, seed, patch):
    # A lease taken to check a file is in use is broken, with this signal, by
    # anyone opening it meanwhile; we only hold it for an instant
    signal.signal(signal.SIGIO, signal.SIG_IGN)
    name = os.path.basename(settings_path)
    hfd = open_settings_dir(settings_path)
    lfd = take_lock(hfd)
    stage = None
    staged_stat = None
    staged_sha = None
    committed = False
    try:
        recover_leftovers(hfd)
        try:
            lst = os.stat(name, dir_fd=hfd, follow_symlinks=False)
        except FileNotFoundError:
            lst = None
        if lst is not None and stat.S_ISLNK(lst.st_mode):
            raise Refuse(11, "settings.json is a link; Hoverview won't write through it")

        cur_fd = None
        if lst is None:
            if not patch and not seed:
                return
            rev = None
            merged = dict(seed)
            merged.update(patch)
        else:
            try:
                cur_fd = os.open(name, O_READ, dir_fd=hfd)
            except OSError as e:
                if e.errno == errno.ELOOP:
                    raise Refuse(11, "settings.json is a link; Hoverview won't write through it")
                raise Refuse(4, "settings.json cannot be read (%s)" % os.strerror(e.errno))
            read_stat, data = read_regular(cur_fd)
            rev = hashlib.sha256(data).hexdigest()
            current = parse_object(data)
            if all(k in current and current[k] == v for k, v in patch.items()):
                os.close(cur_fd)
                return
            merged = dict(current)
            merged.update(patch)

        stage = STAGE_PREFIX + secrets.token_hex(6)
        sfd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=hfd)
        fds = [sfd]
        try:
            staged_stat = os.fstat(sfd)
            staged_access = None
            if cur_fd is not None:
                copy_metadata(cur_fd, sfd)
                staged_access = access_of(sfd)
                os.close(cur_fd)
                cur_fd = None
            payload = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            if len(payload) > MAX_BYTES:
                raise Refuse(15, "The settings would be larger than 1 MiB, nothing changed")
            write_all(sfd, payload)
            staged_sha = hashlib.sha256(payload).hexdigest()
            if rev is None:
                try:
                    renameat2(hfd, stage, name, RENAME_NOREPLACE)
                except FileExistsError:
                    raise Refuse(9, "settings.json changed meanwhile, try again")
                except OSError as e:
                    raise Refuse(5, "Could not save settings.json (%s)" % os.strerror(e.errno))
                committed = True
            else:
                try:
                    commit_exchange(hfd, name, stage, fds, staged_sha, read_stat, rev, staged_access)
                except Settled:
                    # The staged name no longer holds anything we may delete blindly
                    stage = None
                    raise
                committed = True
            # The new file must still be the one in place
            if not same_file(os.stat(name, dir_fd=hfd, follow_symlinks=False), os.fstat(fds[0])):
                raise Refuse(9, "settings.json was replaced right after the save, check it")
        finally:
            if fds[0] is not None:
                os.close(fds[0])
        os.fsync(hfd)

        rfd = os.open(name, O_READ, dir_fd=hfd)
        try:
            _, back = read_regular(rfd)
        finally:
            os.close(rfd)
        written = parse_object(back)
        if not all(k in written and written[k] == v for k, v in patch.items()):
            raise Refuse(6, "Could not confirm the change in settings.json")
    finally:
        if stage is not None and staged_stat is not None and not committed:
            # Whatever is at the staged name is removed only if it is our file
            discard(hfd, stage, staged_stat, staged_sha)
        os.close(lfd)
        os.close(hfd)


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: save-settings.py SETTINGS_PATH SEED_JSON PATCH_JSON\n")
        return 5
    try:
        if len(argv[2]) + len(argv[3]) > MAX_BYTES:
            raise ValueError("too large")
        seed = json.loads(argv[2])
        patch = json.loads(argv[3])
        if not isinstance(seed, dict) or not isinstance(patch, dict):
            raise ValueError("not objects")
    except (ValueError, RecursionError):
        sys.stderr.write("Bad settings patch\n")
        return 5
    code = 0
    try:
        save(argv[1], seed, patch)
    except Refuse as e:
        sys.stderr.write(e.message + "\n")
        code = e.code
    except OSError as e:
        sys.stderr.write("Could not save settings.json (%s)\n" % os.strerror(e.errno or 0))
        code = 5
    if RECOVERED:
        sys.stderr.write("Kept a file left by an interrupted save as %s in %s\n"
                         % (", ".join(RECOVERED), os.path.dirname(argv[1])))
    if KEPT_BUSY:
        sys.stderr.write("Kept %s in %s because it may hold edits made after it was replaced\n"
                         % (", ".join(KEPT_BUSY), os.path.dirname(argv[1])))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
