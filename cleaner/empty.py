"""Empty folders: folders with nothing in them except other empty folders. Only the outermost one is listed."""

import os
import stat

from .fsutil import clean_roots, is_link, norm, profile_folder, protected, skip_dir
from .remove import RECYCLE, Target, remove


def scan(roots, progress):
    """[(folder, root)] sorted by path."""
    found = []

    def look(d, root):
        """True when d is empty. Findings below a folder that is itself empty are replaced by that folder."""
        progress.step(d)
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            return False
        bare, below = True, []
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                bare = False
                continue
            if is_link(st) or not stat.S_ISDIR(st.st_mode) or skip_dir(e, st):
                bare = False
            elif look(e.path, root):
                below.append(e.path)
            else:
                bare = False
        if bare and d != root and not profile_folder(d):
            return True
        found.extend((b, root) for b in below)
        return False

    for r in clean_roots(roots):
        if not protected(r):
            look(r, r)
    return sorted(found, key=lambda x: norm(x[0]))


def clean(picked, progress, mode=RECYCLE):
    return remove([Target(p, root, must_be_empty=True) for p, root in picked], mode, progress)
