# sshcopy

Copy folders to an SSH'd machine using **exactly the scp command format**, but
automatically **skip everything in `.gitignore`** — with an optional **TUI** that
shows the size and file-count of every subfolder so you can skip the big ones
before sending.

```
sshcopy -r ./myproject user@server:/srv/apps
```

That copies `myproject` to `/srv/apps/myproject` on the server, leaving out
`node_modules/`, `dist/`, `*.log`, and anything else your `.gitignore` excludes.

## Why

`scp -r` happily uploads your 800 MB `node_modules`, your `.venv`, and your build
output. `rsync` can exclude them but its filter rules aren't quite gitignore and
the flags are fiddly. `sshcopy` keeps scp's familiar interface, defers to **git**
for ignore decisions (so the result matches exactly what git would track), and
lets you eyeball-and-skip large folders interactively first.

## Install

```bash
cd sshcopy
./install.sh
```

This symlinks the `sshcopy` executable into `~/.local/bin` (creating it and
adding it to your PATH if needed). Override the location with
`SSHCOPY_BIN_DIR=/usr/local/bin ./install.sh`. Uninstall with
`./install.sh --uninstall`.

It's a single self-contained Python 3 script (standard library only — no `pip
install`), so you can also just symlink it yourself:

```bash
ln -s "$PWD/sshcopy" ~/.local/bin/sshcopy
```

## Usage

```
sshcopy [options] SRC [SRC ...] [user@]HOST:DEST
sshcopy [options] SRC [SRC ...] LOCAL_DEST        # colon-less dest = local copy
```

### scp-compatible options

| flag | meaning |
|------|---------|
| `-r` | recurse into directories (always on; accepted for parity) |
| `-P port` | remote port (translated to ssh's `-p`) |
| `-i identity` | ssh private-key file |
| `-o ssh_option` | pass an `ssh -o` option (repeatable) |
| `-F ssh_config` | ssh config file |
| `-J destination` | ssh ProxyJump / bastion host |
| `-C` | compress the transfer (gzip) |
| `-p` | preserve perms/timestamps (tar does this by default) |
| `-q` | quiet — no progress bar |
| `-v` | verbose ssh |

### sshcopy extras

| flag | meaning |
|------|---------|
| `-t`, `--tui` | review files in a TUI and skip subfolders before copying |
| `--git` | also copy the `.git` directory (sync full repo history) |
| `--dry-run` | print what would be sent (destination, file count, size, command) and exit |
| `--list` | with `--dry-run`, also print every file path |
| `--no-gitignore` | copy every file (don't consult `.gitignore`) — still skips `.git/` |
| `--exclude PATTERN` | extra gitignore-style pattern to skip (repeatable) |

### Syncing a whole git repo (with history)

By default `.git/` is **not** copied — you usually want the working tree, not the
(often huge) object database. To send the full repo so the remote has history and
is a usable checkout, add `--git`:

```bash
sshcopy --git ./myproject user@server:~      # → ~/myproject, incl. ~/myproject/.git
```

The result is a real repo on the far side — `git log`, `git status`, and
`git checkout` all work there. Pair it with `--tui --git` to see how big `.git/`
is and skip it interactively if you change your mind.

## TUI mode

```bash
sshcopy --tui ./myproject user@server:/srv/apps
```

Each source is shown as a tree, **largest first**, with the number of files and
total size of every subfolder/file:

```
sshcopy  ->  user@server:/srv/apps
sources: ./myproject
selected: 1284 files, 42.3 MB   of   1310 files, 318.7 MB

  [x] v myproject/
    [ ] > .venv/                          612   210.4 MB
    [x] > src/                            930    38.1 MB
    [x] > assets/                         210     3.9 MB
    [x]   README.md                         1     4.2 KB
```

| key | action |
|-----|--------|
| `up`/`down` or `j`/`k` | move |
| `space` | skip / keep the highlighted item (and everything under it) |
| `right`/`left` or `l`/`h` | expand / collapse a folder |
| `a` / `n` | select all / none |
| `enter` | start the copy with the current selection |
| `q` / `esc` | cancel |

The "selected" line updates live, so you can watch the transfer size drop as you
skip folders. **What you see is exactly what gets sent.**

## How it works

- **File list.** If a source is inside a git work tree, the list comes from
  `git ls-files --cached --others --exclude-standard` — identical to git's own
  ignore logic (honours nested `.gitignore`, `.git/info/exclude`, and your global
  ignore file). Outside a repo, a built-in matcher reads `.gitignore` directly.
- **Transport.** The selected files are packed into a tar stream *in process* and
  piped into `ssh HOST 'tar -x -C DEST'`. Only `tar` is needed on the remote — no
  rsync or scp required there. A colon-less destination extracts locally instead.
- **scp parity.** `myproject` lands at `DEST/myproject` just like `scp -r`. The
  scp-specific `-P` (port) is translated to ssh's `-p` for you.

### Requirements

- Local: Python 3.6+ (uses only the standard library), `ssh`.
- Remote: `tar` (and `gzip` if you use `-C`). Both are present on essentially
  every Unix host.

## Notes & limits

- Symlinks are copied as symlinks. The `.git/` directory is excluded by default
  (even with `--no-gitignore`); use `--git` to include it.
- `-l` (bandwidth limit) is accepted for scp compatibility but not enforced.
- The non-git `.gitignore` fallback covers the common pattern syntax
  (`*.log`, `build/`, `/dist`, `**/tmp`, `!negation`); for 100% fidelity, run it
  from inside the repo so it uses git.

## Tests

```bash
python3 tests/test_sshcopy.py
```

Covers gitignore enumeration (git-backed and fallback), tree aggregation,
scp-target parsing, and a full end-to-end local transfer.
