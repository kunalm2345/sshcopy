#!/usr/bin/env bash
# Install sshcopy onto your PATH by symlinking the executable into a bin dir.
#
# Strategy:
#   1. Prefer ~/.local/bin (create it if missing). If it isn't already on PATH,
#      add it via the appropriate shell rc file.
#   2. Symlink <repo>/sshcopy -> <bindir>/sshcopy (idempotent).
#
# Usage:  ./install.sh            # install
#         ./install.sh --uninstall

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$REPO_DIR/sshcopy"
BIN_DIR="${SSHCOPY_BIN_DIR:-$HOME/.local/bin}"
LINK="$BIN_DIR/sshcopy"

uninstall() {
  if [ -L "$LINK" ] || [ -e "$LINK" ]; then
    rm -f "$LINK"
    echo "removed $LINK"
  else
    echo "nothing to remove at $LINK"
  fi
  exit 0
}

[ "${1:-}" = "--uninstall" ] && uninstall

if [ ! -f "$SRC" ]; then
  echo "error: $SRC not found" >&2
  exit 1
fi
chmod +x "$SRC"

mkdir -p "$BIN_DIR"

# Symlink (replace an existing link/file pointing elsewhere).
ln -sf "$SRC" "$LINK"
echo "linked  $LINK -> $SRC"

# Is BIN_DIR already on PATH?
case ":$PATH:" in
  *":$BIN_DIR:"*) on_path=1 ;;
  *)              on_path=0 ;;
esac

if [ "$on_path" -eq 1 ]; then
  echo "PATH    $BIN_DIR is already on your PATH"
else
  # Pick a shell rc to update.
  rc="$HOME/.zshrc"
  case "${SHELL:-}" in
    *bash) rc="$HOME/.bashrc" ;;
    *zsh)  rc="$HOME/.zshrc" ;;
  esac
  line="export PATH=\"$BIN_DIR:\$PATH\""
  if [ -f "$rc" ] && grep -qF "$BIN_DIR" "$rc"; then
    echo "PATH    $BIN_DIR referenced in $rc already"
  else
    printf '\n# added by sshcopy install.sh\n%s\n' "$line" >> "$rc"
    echo "PATH    added $BIN_DIR to PATH in $rc"
  fi
  echo "        run:  source \"$rc\"   (or open a new terminal)"
fi

echo
echo "done. try:  sshcopy --help"
