"""Duplicate files (size, then a sample of the contents, then all of it) and folders with the same contents.

One rule holds everywhere: at least one unchanged copy of every file must stay. `conflicts` checks it for the ticked
paths before you confirm, and `clean` checks it again on the disk right before each removal."""

import hashlib
import os
import stat
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .fsutil import HIDDEN_SYSTEM, Cancelled, clean_roots, inside, is_link, is_ssd, norm, profile_folder, protected, skip_dir
from .remove import RECYCLE, Bin, Report, Target, remove

SAMPLE, CHUNK = 64 * 1024, 1024 * 1024


@dataclass(eq=False)
class Rec:
    path: str
    size: int
    root: str
    shown: bool                    # hidden and tiny files only count when comparing folders
    mtime_ns: int = 0
    digest: str = ""


@dataclass
class FileGroup:
    size: int
    files: list

    @property
    def wasted(self):
        return self.size * (len(self.files) - 1)


@dataclass
class FolderGroup:
    size: int
    count: int
    same_names: bool
    folders: list                  # (path, root)

    @property
    def wasted(self):
        return self.size * (len(self.folders) - 1)


@dataclass
class _Dir:
    path: str
    root: str
    files: list = field(default_factory=list)
    dirs: list = field(default_factory=list)
    whole: bool = True             # everything in it was seen


@dataclass
class Result:
    files: list = field(default_factory=list)      # FileGroup
    folders: list = field(default_factory=list)    # FolderGroup
    by_digest: dict = field(default_factory=dict)  # digest: [Rec], also the ones not shown
    under: dict = field(default_factory=dict)      # normalised folder path: [Rec] for each listed folder
    scanned: int = 0
    unread: int = 0


def _walk(root, min_size, res, progress):
    """All folders below root, parents first."""
    top, out = _Dir(root, root), []
    todo = [top]
    while todo:
        d = todo.pop()
        out.append(d)
        progress.step(d.path)
        try:
            with os.scandir(d.path) as it:
                entries = list(it)
        except OSError:
            d.whole = False
            res.unread += 1
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                d.whole = False
                res.unread += 1
                continue
            if is_link(st):
                d.whole = False
            elif stat.S_ISDIR(st.st_mode):
                if skip_dir(e, st):
                    d.whole = False
                    continue
                sub = _Dir(e.path, root)
                d.dirs.append(sub)
                todo.append(sub)
            else:
                shown = st.st_size >= max(1, min_size) and not st.st_file_attributes & HIDDEN_SYSTEM
                d.files.append(Rec(e.path, st.st_size, root, shown))
                res.scanned += 1
    return out


def _hash(path, size, whole, progress):
    progress.step()                                # so the stop button also works between files
    h = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as f:
        if not whole:
            h.update(f.read(SAMPLE))
            f.seek(size - SAMPLE)
            h.update(f.read(SAMPLE))
        else:
            while chunk := f.read(CHUNK):
                progress.step()
                h.update(chunk)
    return h.hexdigest()


def _split(recs, key):
    groups = defaultdict(list)
    for r in recs:
        k = key(r)
        if k is not None:
            groups[k].append(r)
    return [g for g in groups.values() if len(g) > 1]


def _one_name_each(recs):
    """Hard links are one file with two names, not two copies: keep the first name."""
    seen, out = set(), []
    for r in recs:
        try:
            st = os.stat(r.path, follow_symlinks=False)
        except OSError:
            continue
        if st.st_size != r.size:
            continue
        r.mtime_ns = st.st_mtime_ns
        key = (st.st_dev, st.st_ino) if st.st_ino else norm(r.path)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _find_files(recs, res, progress, workers):
    same_size = [g for g in (_one_name_each(g) for g in _split(recs, lambda r: r.size or None)) if len(g) > 1]

    def pass_(groups, whole, label):
        def one(r):
            try:
                return _hash(r.path, r.size, whole or r.size <= 2 * SAMPLE, progress)
            except OSError:
                return None
        todo = sorted((r for g in groups for r in g), key=lambda r: norm(r.path))      # in folder order: kinder to a hard drive
        total, done, sums = sum(r.size if whole else 1 for r in todo), 0, {}
        with ThreadPoolExecutor(workers) as pool:
            for r, digest in zip(todo, pool.map(one, todo)):
                done += r.size if whole else 1
                progress.step(f"{label}: {r.path}", done, total)
                if digest:
                    sums[r] = digest
                else:
                    res.unread += 1
        return [s for g in groups for s in _split(g, lambda r: sums.get(r))], sums

    groups, sums = pass_(same_size, False, "Comparing samples")
    small = [g for g in groups if g[0].size <= 2 * SAMPLE]                  # already read completely
    big, big_sums = pass_([g for g in groups if g[0].size > 2 * SAMPLE], True, "Comparing contents")
    sums.update(big_sums)
    for g in small + big:
        for r in g:
            r.digest = f"{r.size}:{sums[r]}"
        res.by_digest[g[0].digest] = g
        shown = [r for r in g if r.shown]
        if len(shown) > 1:
            res.files.append(FileGroup(g[0].size, sorted(shown, key=lambda r: norm(r.path))))
    res.files.sort(key=lambda g: -g.wasted)


def _find_folders(dirs, res):
    """Folders where every file also exists in another folder with exactly the same set of contents."""
    inner, same = {}, defaultdict(list)            # inner: folder -> [(Rec, path inside the folder)]
    for d in reversed(dirs):                       # children before parents
        subs = [inner.get(id(s)) for s in d.dirs]
        if not d.whole or any(s is None for s in subs) or any(r.size and not r.digest for r in d.files):
            continue
        recs = [(r, os.path.basename(r.path)) for r in d.files]
        for s, sub in zip(d.dirs, subs):
            recs += [(r, os.path.join(os.path.basename(s.path), rel)) for r, rel in sub]
        inner[id(d)] = recs
        if d.path != d.root and not profile_folder(d.path) and any(r.size for r, _ in recs):
            same[tuple(sorted(r.digest for r, _ in recs))].append(d)
    groups = []
    for ds in same.values():
        ds = [d for d in ds if not any(inside(d.path, o.path) for o in ds)]
        if len(ds) > 1:
            groups.append(ds)
    listed = {norm(d.path) for ds in groups for d in ds}

    def covered(d):
        p = os.path.dirname(norm(d.path))
        while len(p) > 3:
            if p in listed:
                return True
            p, last = os.path.dirname(p), p
            if p == last:
                break
        return False

    for ds in groups:
        if all(covered(d) for d in ds):
            continue                               # parts of bigger duplicate folders
        names = {tuple(sorted((rel.lower(), r.digest) for r, rel in inner[id(d)])) for d in ds}
        recs = inner[id(ds[0])]
        res.folders.append(FolderGroup(sum(r.size for r, _ in recs), len(recs), len(names) == 1,
                                       sorted(((d.path, d.root) for d in ds), key=lambda x: norm(x[0]))))
        for d in ds:
            res.under[norm(d.path)] = [r for r, _ in inner[id(d)]]
    res.folders.sort(key=lambda g: -g.wasted)


def scan(roots, progress, min_size=1):
    res, dirs = Result(), []
    for r in clean_roots(roots):
        if not protected(r):
            dirs += _walk(r, min_size, res, progress)
    workers = 8 if dirs and all(is_ssd(r) for r in {d.root for d in dirs}) else 1
    _find_files([f for d in dirs for f in d.files], res, progress, workers)
    progress.step("Comparing folders", 0, 0)
    _find_folders(dirs, res)
    return res


def _gone(res, files, folders):
    """Records that would go: ticked files, and everything in ticked folders."""
    want = {norm(p) for p in files}
    gone = {r for g in res.files for r in g.files if norm(r.path) in want}
    for p in folders:
        gone.update(res.under[norm(p)])
    return gone


def conflicts(res, files, folders):
    """Contents that would lose their last copy: [[paths]]. Must be empty before anything is removed."""
    gone = _gone(res, files, folders)
    return [[r.path for r in res.by_digest[d]] for d in {r.digest for r in gone if r.digest}
            if all(r in gone for r in res.by_digest[d])]


def freed(res, files, folders):
    return sum(r.size for r in _gone(res, files, folders))


def _same(r):
    try:
        st = os.stat(r.path, follow_symlinks=False)
        return st.st_size == r.size and st.st_mtime_ns == r.mtime_ns
    except OSError:
        return False


def _stamp(r):
    if r.size:
        return r.size, r.mtime_ns
    return 0, os.stat(r.path, follow_symlinks=False).st_mtime_ns          # empty files are never hashed or stamped


def clean(res, files, folders, progress, mode=RECYCLE):
    bad = conflicts(res, files, folders)
    if bad:
        raise ValueError(f"Every copy of {len(bad)} file(s) is ticked")
    gone = _gone(res, files, folders)
    report, bin_ = Report(), Bin()
    roots = {norm(r.path): r for r in gone}
    folder_root = {norm(p): root for g in res.folders for p, root in g.folders}
    inside_folder = {r for p in folders for r in res.under[norm(p)]}
    jobs = [(p, res.under[norm(p)], folder_root[norm(p)]) for p in folders]
    jobs += [(p, [roots[norm(p)]], roots[norm(p)].root) for p in files if roots[norm(p)] not in inside_folder]
    for n, (path, recs, root) in enumerate(jobs):
        try:
            progress.step(path, n, len(jobs))
        except Cancelled:
            report.cancelled = True
            break
        lost = next((r for r in recs if r.digest and not any(o not in gone and _same(o) for o in res.by_digest[r.digest])), None)
        if lost:
            report.skipped.append((path, "the copy to keep has changed or is gone"))
            continue
        try:
            expect = {norm(r.path): _stamp(r) for r in recs}
        except OSError:
            report.skipped.append((path, "changed since the scan"))
            continue
        one = remove([Target(path, root, atomic=True, expect=expect)], mode, progress, bin_)
        report.removed += one.removed
        report.skipped += one.skipped
        if one.cancelled:
            report.cancelled = True
            break
    return report


