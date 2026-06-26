#!/usr/bin/env python3
"""PTY smoke test for the curses TUI. Cannot hang (SIGALRM watchdog)."""
import fcntl, os, pty, select, shutil, signal, struct, sys, tempfile, termios, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(REPO, "sshcopy")


def make_src():
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "big"))
    os.makedirs(os.path.join(d, "src"))
    open(os.path.join(d, ".gitignore"), "w").write("*.log\n")
    open(os.path.join(d, "big", "data.bin"), "wb").write(b"x" * 200000)
    open(os.path.join(d, "src", "app.py"), "w").write("print(1)\n")
    open(os.path.join(d, "main.py"), "w").write("m\n")
    open(os.path.join(d, "noise.log"), "w").write("ignore\n")
    return d


def drive(argv, keys):
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "xterm"
        os.execvp(sys.executable, [sys.executable, EXE] + argv)
        os._exit(127)
    # set a sane window size on the master so curses sees 24x90
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 90, 0, 0))
    out = bytearray()

    def drain(timeout=0.2):
        while select.select([fd], [], [], timeout)[0]:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return
            if not chunk:
                return
            out.extend(chunk)

    time.sleep(0.8)  # let curses initialise
    drain(0.3)
    for k in keys:
        os.write(fd, k)
        time.sleep(0.4)
        drain(0.3)
    try:
        os.close(fd)
    except OSError:
        pass
    _, status = os.waitpid(pid, 0)
    return out.decode(errors="replace"), os.waitstatus_to_exitcode(status)


def main():
    signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(SystemExit("TIMEOUT")))
    signal.alarm(40)
    failures = []

    def check(c, m):
        print(("  ok   " if c else "  FAIL ") + m)
        if not c:
            failures.append(m)

    # 1) render + cancel
    src, dst = make_src(), tempfile.mkdtemp()
    out, code = drive(["--tui", src, dst], [b"j", b"q"])
    if "Traceback" in out:
        print(out)
    check("selected:" in out, "render: shows live 'selected:' totals")
    check("big" in out and "src" in out, "render: shows subfolders big/ and src/")
    check(code == 1, "cancel ('q') exits 1 (got %s)" % code)
    check(os.listdir(dst) == [], "cancel copies nothing")
    shutil.rmtree(src); shutil.rmtree(dst)

    # 2) cursor starts on the source root; 'j' moves to the biggest child (big/),
    #    space skips it, Enter confirms.
    src, dst = make_src(), tempfile.mkdtemp()
    out, code = drive(["--tui", src, dst], [b"j", b" ", b"\r"])
    if "Traceback" in out:
        print(out)
    base = os.path.join(dst, os.path.basename(src))
    copied = sorted(
        os.path.relpath(os.path.join(r, f), base)
        for r, _, fs in os.walk(base) for f in fs
    ) if os.path.isdir(base) else []
    check(code == 0, "confirm (Enter) exits 0 (got %s)" % code)
    check("big/data.bin" not in copied, "skipped 'big/' is not copied")
    check("main.py" in copied, "kept files (main.py) are copied")
    check("noise.log" not in copied, "gitignored noise.log not copied")
    print("  copied:", copied)
    shutil.rmtree(src); shutil.rmtree(dst)

    print()
    print("TUI smoke: " + ("FAILED" if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
