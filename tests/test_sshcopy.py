#!/usr/bin/env python3
"""Tests for sshcopy. Run: python3 tests/test_sshcopy.py

Covers the parts that don't need a real remote: gitignore enumeration (both the
git-backed path and the fallback matcher), tree aggregation, scp-target
parsing, and a full end-to-end *local* transfer (tar stream -> local tar -x).
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOD_PATH = os.path.join(os.path.dirname(HERE), "sshcopy")

spec = importlib.util.spec_from_loader("sshcopy", importlib.machinery.SourceFileLoader("sshcopy", MOD_PATH))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

_failures = []


def check(cond, msg):
    if cond:
        print("  ok   " + msg)
    else:
        print("  FAIL " + msg)
        _failures.append(msg)


def write(path, content=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)


# --------------------------------------------------------------------------- #


def test_human():
    print("human()")
    check(sc.human(0) == "0 B", "0 bytes")
    check(sc.human(1023) == "1023 B", "1023 bytes")
    check(sc.human(1024) == "1.0 KB", "1 KB")
    check(sc.human(1536) == "1.5 KB", "1.5 KB")
    check(sc.human(1048576) == "1.0 MB", "1 MB")


def test_parse_target():
    print("parse_target()")
    t = sc.parse_target("user@host:/srv/app")
    check(t == {"remote": True, "host": "user@host", "dest": "/srv/app"}, "user@host:/srv/app")
    t = sc.parse_target("host:rel/path")
    check(t["remote"] and t["host"] == "host" and t["dest"] == "rel/path", "host:rel")
    t = sc.parse_target("host:")
    check(t["remote"] and t["dest"] == "", "host: empty dest")
    t = sc.parse_target("./local/dir")
    check(not t["remote"] and t["dest"] == "./local/dir", "local path stays local")
    t = sc.parse_target("/abs/local")
    check(not t["remote"], "abs local path")
    # a colon after a slash is NOT a remote separator (scp rule)
    t = sc.parse_target("./weird:name")
    check(not t["remote"], "colon after slash is local")


def test_gitignore_matcher():
    print("GitIgnore fallback matcher")
    gi = sc.GitIgnore("", ["*.log", "build/", "/dist", "**/tmp", "!keep.log", "# comment", ""])
    check(gi.decision("a.log", False) is True, "*.log matches a.log")
    check(gi.decision("sub/a.log", False) is True, "*.log matches nested")
    check(gi.decision("keep.log", False) is False, "!keep.log re-includes")
    check(gi.decision("build", True) is True, "build/ matches dir")
    check(gi.decision("build", False) is None, "build/ ignores plain file")
    check(gi.decision("dist", True) is True, "/dist anchored matches root dist")
    check(gi.decision("sub/dist", True) is None, "/dist does not match nested dist")
    check(gi.decision("x/y/tmp", True) is True, "**/tmp matches deep tmp")
    check(gi.decision("src/main.py", False) is None, "normal file not ignored")


def test_walk_fallback():
    print("enumerate_files() fallback (no git)")
    d = tempfile.mkdtemp()
    try:
        write(os.path.join(d, ".gitignore"), "*.log\nbuild/\n")
        write(os.path.join(d, "main.py"), "x")
        write(os.path.join(d, "debug.log"), "x")
        write(os.path.join(d, "build", "out.o"), "x")
        write(os.path.join(d, "src", "a.py"), "x")
        write(os.path.join(d, "src", "a.log"), "x")
        files = sc.enumerate_files(d, use_gitignore=True)
        check("main.py" in files, "keeps main.py")
        check("src/a.py" in files, "keeps src/a.py")
        check(".gitignore" in files, "keeps .gitignore itself")
        check("debug.log" not in files, "drops debug.log")
        check("src/a.log" not in files, "drops nested *.log")
        check(not any(f.startswith("build/") for f in files), "drops build/ dir")
    finally:
        shutil.rmtree(d)


def test_git_enumeration():
    print("enumerate_files() via git ls-files")
    if not shutil.which("git"):
        print("  skip (no git)")
        return
    d = tempfile.mkdtemp()
    try:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        write(os.path.join(d, ".gitignore"), "*.log\nnode_modules/\nbuild/\n")
        write(os.path.join(d, "main.py"), "print(1)\n")
        write(os.path.join(d, "src", "app.py"), "x")
        write(os.path.join(d, "debug.log"), "noise")
        write(os.path.join(d, "node_modules", "dep", "index.js"), "x")
        write(os.path.join(d, "build", "out.bin"), "x")
        write(os.path.join(d, "untracked.py"), "x")  # untracked but not ignored
        subprocess.run(["git", "-C", d, "init", "-q"], check=True, env=env)
        subprocess.run(["git", "-C", d, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", d, "commit", "-q", "-m", "init"], check=True, env=env)

        files = sc.enumerate_files(d, use_gitignore=True)
        check("main.py" in files, "git keeps tracked main.py")
        check("src/app.py" in files, "git keeps nested src/app.py")
        check("untracked.py" in files, "git keeps untracked-but-not-ignored")
        check("debug.log" not in files, "git drops *.log")
        check(not any(f.startswith("node_modules/") for f in files), "git drops node_modules")
        check(not any(f.startswith("build/") for f in files), "git drops build")

        # subdirectory source: paths must be relative to that subdir
        sub_files = sc.enumerate_files(os.path.join(d, "src"), use_gitignore=True)
        check(sub_files == ["app.py"], "subdir source -> relative paths (got %r)" % sub_files)

        # --no-gitignore copies ignored files too (but never .git)
        allf = sc.enumerate_files(d, use_gitignore=False)
        check("debug.log" in allf, "--no-gitignore includes ignored files")
        check(not any(f.startswith(".git/") for f in allf), "--no-gitignore still skips .git")
    finally:
        shutil.rmtree(d)


def test_tree_and_selection():
    print("build_tree() + selection aggregation")
    leaves = [
        {"abs_path": "/x/app/a.py", "arcname": "app/a.py", "size": 100, "is_link": False},
        {"abs_path": "/x/app/big/data.bin", "arcname": "app/big/data.bin", "size": 5000, "is_link": False},
        {"abs_path": "/x/app/big/more.bin", "arcname": "app/big/more.bin", "size": 3000, "is_link": False},
        {"abs_path": "/x/app/small/t.txt", "arcname": "app/small/t.txt", "size": 10, "is_link": False},
    ]
    root = sc.build_tree(leaves)
    sc.recompute_selection(root)
    check(root.nleaves == 4, "4 leaves total")
    check(root.nbytes == 8110, "total bytes 8110")
    check(root.sel_leaves == 4, "all selected initially")

    app = root.children[0]
    check(app.name == "app", "top node is app")
    # children sorted biggest-first: big (8000) before small (10) before a.py (100)? a.py=100
    names = [c.name for c in app.children]
    check(names[0] == "big", "biggest subfolder first (got %r)" % names)

    big = next(c for c in app.children if c.name == "big")
    sc.set_selected(big, False)
    sc.recompute_selection(root)
    check(root.sel_bytes == 110, "after skipping big -> 110 bytes selected")
    check(sc.node_state(big) == "none", "big is fully deselected")
    check(sc.node_state(app) == "partial", "app is partially selected")

    selected = sc.collect_selected(root)
    arcs = sorted(n.arcname for n in selected)
    check(arcs == ["app/a.py", "app/small/t.txt"], "collect_selected drops skipped (got %r)" % arcs)


def test_remote_command():
    print("build_remote_command() quoting + preflight")
    cmd = sc.build_remote_command("/srv/my app", False)
    check("mkdir -p" in cmd and "tar -xpf -" in cmd, "plain remote cmd shape")
    check("'/srv/my app'" in cmd, "spaces are quoted")
    check("-w" in cmd and "exit 3" in cmd, "has a writability preflight")
    cmd_z = sc.build_remote_command("~/dest", True)
    check("tar -xzpf -" in cmd_z, "compress adds z")
    check("d=~/" in cmd_z, "leading ~ kept expandable")


def _leaves_from(paths_and_sizes):
    """Make a real source tree and return selected leaf Nodes for streaming."""
    src = tempfile.mkdtemp()
    leaves_in = []
    for arc, size in paths_and_sizes:
        full = os.path.join(src, arc)
        write(full, "x" * size)
        leaves_in.append({"abs_path": full, "arcname": "pkg/" + arc,
                          "size": size, "is_link": False})
    root = sc.build_tree(leaves_in)
    sc.recompute_selection(root)
    return src, sc.collect_selected(root)


def _run_remote_snippet(dest, leaves):
    """Run the remote command snippet via local `sh -c`, feeding the tar stream.

    This exercises the exact shell that runs on the far side of ssh.
    Returns (exit_code, stderr_text).
    """
    cmd = sc.build_remote_command(dest, False)
    proc = subprocess.Popen(["sh", "-c", cmd],
                            stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        sc.stream_tar(leaves, proc.stdin, False)
    except (BrokenPipeError, OSError):
        pass
    try:
        proc.stdin.close()
    except OSError:
        pass
    err = proc.stderr.read().decode(errors="replace")
    rc = proc.wait()
    return rc, err


def test_preflight_unwritable():
    print("remote preflight: unwritable destination fails fast")
    parent = tempfile.mkdtemp()
    src = None
    try:
        locked = os.path.join(parent, "locked")
        os.mkdir(locked)
        os.chmod(locked, 0o500)  # r-x, NOT writable
        dest = os.path.join(locked, "sub")  # cannot be created here
        src, leaves = _leaves_from([("a.txt", 100), ("b/c.txt", 200)])
        rc, err = _run_remote_snippet(dest, leaves)
        check(rc == 3, "exits 3 on unwritable dest (got %d)" % rc)
        check("not writable" in err, "prints one clear 'not writable' message")
        check("Cannot mkdir" not in err, "no per-file tar error flood")
    finally:
        if os.path.exists(os.path.join(parent, "locked")):
            os.chmod(os.path.join(parent, "locked"), 0o700)
        shutil.rmtree(parent)
        if src:
            shutil.rmtree(src)


def test_preflight_writable():
    print("remote preflight: writable destination extracts normally")
    dest = tempfile.mkdtemp()
    src = None
    try:
        src, leaves = _leaves_from([("a.txt", 50), ("b/c.txt", 75)])
        rc, err = _run_remote_snippet(dest, leaves)
        check(rc == 0, "exits 0 on writable dest (got %d): %s" % (rc, err))
        check(os.path.isfile(os.path.join(dest, "pkg", "a.txt")), "pkg/a.txt extracted")
        check(os.path.isfile(os.path.join(dest, "pkg", "b", "c.txt")), "pkg/b/c.txt extracted")
    finally:
        shutil.rmtree(dest)
        if src:
            shutil.rmtree(src)


def test_local_dest_unwritable():
    print("local dest: unwritable parent reports cleanly (no traceback)")
    parent = tempfile.mkdtemp()
    src = None
    try:
        locked = os.path.join(parent, "locked")
        os.mkdir(locked)
        os.chmod(locked, 0o500)
        src = tempfile.mkdtemp()
        write(os.path.join(src, "x.txt"), "hi")
        rc = sc.main([src, os.path.join(locked, "sub")])
        check(rc == 1, "returns 1 on unwritable local dest (got %s)" % rc)
    finally:
        os.chmod(os.path.join(parent, "locked"), 0o700)
        shutil.rmtree(parent)
        if src:
            shutil.rmtree(src)


def test_end_to_end_local():
    print("end-to-end local transfer (tar stream -> tar -x)")
    src = tempfile.mkdtemp()
    dst = tempfile.mkdtemp()
    try:
        write(os.path.join(src, ".gitignore"), "*.log\nbuild/\n")
        write(os.path.join(src, "main.py"), "print('hi')\n")
        write(os.path.join(src, "src", "app.py"), "APP\n")
        write(os.path.join(src, "noise.log"), "should not copy\n")
        write(os.path.join(src, "build", "junk.o"), "nope\n")

        rc = sc.main([src, dst])
        check(rc == 0, "main() returns 0")

        base = os.path.join(dst, os.path.basename(src))
        check(os.path.isfile(os.path.join(base, "main.py")), "main.py copied")
        check(os.path.isfile(os.path.join(base, "src", "app.py")), "src/app.py copied")
        check(not os.path.exists(os.path.join(base, "noise.log")), "noise.log NOT copied")
        check(not os.path.exists(os.path.join(base, "build")), "build/ NOT copied")
        with open(os.path.join(base, "src", "app.py")) as f:
            check(f.read() == "APP\n", "content intact")
    finally:
        shutil.rmtree(src)
        shutil.rmtree(dst)


def test_end_to_end_compress_and_exclude():
    print("end-to-end with -C compress + --exclude")
    src = tempfile.mkdtemp()
    dst = tempfile.mkdtemp()
    try:
        write(os.path.join(src, "keep.py"), "k\n")
        write(os.path.join(src, "secret.env"), "s\n")
        write(os.path.join(src, "data", "x.csv"), "1,2,3\n")
        rc = sc.main(["-C", "--exclude", "*.env", src, dst])
        check(rc == 0, "main() returns 0 with -C/--exclude")
        base = os.path.join(dst, os.path.basename(src))
        check(os.path.isfile(os.path.join(base, "keep.py")), "keep.py copied (gz)")
        check(os.path.isfile(os.path.join(base, "data", "x.csv")), "data/x.csv copied (gz)")
        check(not os.path.exists(os.path.join(base, "secret.env")), "*.env excluded")
    finally:
        shutil.rmtree(src)
        shutil.rmtree(dst)


def test_git_flag():
    print("--git copies a working .git (clone-able on the far side)")
    if not shutil.which("git"):
        print("  skip (no git)")
        return
    src = tempfile.mkdtemp()
    dst = tempfile.mkdtemp()
    try:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        repo = os.path.join(src, "myrepo")
        write(os.path.join(repo, ".gitignore"), "*.log\n")
        write(os.path.join(repo, "main.py"), "print(1)\n")
        write(os.path.join(repo, "skip.log"), "noise\n")
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True, env=env)
        subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "init"], check=True, env=env)

        # without --git: no history
        sc.main([repo, dst])
        base = os.path.join(dst, "myrepo")
        check(not os.path.exists(os.path.join(base, ".git")), "default run omits .git")
        check(os.path.isfile(os.path.join(base, "main.py")), "default run copies work tree")
        shutil.rmtree(base)

        # with --git: full repo, and it is a valid git checkout on the far side
        rc = sc.main(["--git", repo, dst])
        check(rc == 0, "--git run returns 0")
        check(os.path.isfile(os.path.join(base, ".git", "HEAD")), ".git/HEAD copied")
        check(os.path.isdir(os.path.join(base, ".git", "objects")), ".git/objects copied")
        check(not os.path.exists(os.path.join(base, "skip.log")), "still skips gitignored files")
        log = subprocess.run(["git", "-C", base, "log", "--oneline"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        check(log.returncode == 0 and "init" in log.stdout,
              "copied repo has working history (git log -> %r)" % log.stdout.strip())
        status = subprocess.run(["git", "-C", base, "status", "--porcelain"],
                                stdout=subprocess.PIPE, text=True)
        check(status.stdout.strip() == "", "copied repo is clean (tree matches HEAD)")
    finally:
        shutil.rmtree(src)
        shutil.rmtree(dst)


def test_dry_run():
    print("--dry-run")
    src = tempfile.mkdtemp()
    try:
        write(os.path.join(src, "a.py"), "x")
        rc = sc.main(["--dry-run", "--list", src, "user@host:/srv/app"])
        check(rc == 0, "dry-run returns 0 and does not connect")
    finally:
        shutil.rmtree(src)


def test_single_file_source():
    print("single-file source")
    src = tempfile.mkdtemp()
    dst = tempfile.mkdtemp()
    try:
        f = os.path.join(src, "solo.txt")
        write(f, "solo\n")
        rc = sc.main([f, dst])
        check(rc == 0, "copy single file returns 0")
        check(os.path.isfile(os.path.join(dst, "solo.txt")), "solo.txt landed in dest")
    finally:
        shutil.rmtree(src)
        shutil.rmtree(dst)


def main():
    tests = [
        test_human, test_parse_target, test_gitignore_matcher, test_walk_fallback,
        test_git_enumeration, test_tree_and_selection, test_remote_command,
        test_preflight_unwritable, test_preflight_writable, test_local_dest_unwritable,
        test_end_to_end_local, test_end_to_end_compress_and_exclude,
        test_git_flag, test_dry_run, test_single_file_source,
    ]
    for t in tests:
        t()
    print()
    if _failures:
        print("FAILED %d check(s):" % len(_failures))
        for f in _failures:
            print("  - " + f)
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
