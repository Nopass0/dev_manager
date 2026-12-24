#!/usr/bin/env sh
set -e
REPO="Nopass0/dev_manager"
OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS" in
  Linux*)  os="unknown-linux-musl" ;;
  Darwin*) os="apple-darwin" ;;
  *) echo "Unsupported OS: $OS" >&2; exit 1 ;;
esac
case "$ARCH" in
  x86_64|amd64) arch="x86_64" ;;
  aarch64|arm64) arch="aarch64" ;;
  *) echo "Unsupported arch: $ARCH" >&2; exit 1 ;;
esac
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
echo "Downloading dm ($arch-$os) from $REPO..."
# Stage beside the final binary, on the same filesystem.
STAGE="$(mktemp -d "$BIN_DIR/.dm-install.XXXXXX")"
trap 'rm -rf "$STAGE"' 0
trap 'exit 1' 1 2 15
ARCHIVE="$STAGE/dm.tar.gz"
URL="https://github.com/$REPO/releases/latest/download/dm-$arch-$os.tar.gz"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$ARCHIVE" || { rc=$?; echo "The release archive could not be downloaded. Previous installation and shell profiles were not changed." >&2; exit "$rc"; }
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$ARCHIVE" "$URL" || { rc=$?; echo "The release archive could not be downloaded. Previous installation and shell profiles were not changed." >&2; exit "$rc"; }
else
  echo "curl or wget required." >&2; exit 1
fi
# Extract only dm; keep the previous executable untouched until preflight succeeds.
tar -xOzf "$ARCHIVE" dm > "$STAGE/dm" || { rc=$?; echo "Could not extract dm from the release archive. Previous installation and shell profiles were not changed." >&2; exit "$rc"; }
# A zero-byte executable may be treated as a successful shell script.
if [ ! -s "$STAGE/dm" ]; then
  echo "The downloaded dm is empty. Previous installation has not been changed." >&2
  exit 1
fi
chmod +x "$STAGE/dm"
if ! version=$("$STAGE/dm" --version); then
  echo "The downloaded dm cannot run. The previous installation has not been changed." >&2
  exit 1
fi
# A successful exit without the CLI's version line is not a preflight pass.
case "$version" in
  "dm "[0-9]*) printf '%s\n' "$version" ;;
  *) echo "The downloaded dm did not report a dm version. Previous installation has not been changed." >&2; exit 1 ;;
esac
if [ -d "$BIN_DIR/dm" ]; then
  echo "Cannot replace a directory at $BIN_DIR/dm." >&2
  exit 1
fi
mv -f "$STAGE/dm" "$BIN_DIR/dm"
register() {
  rc="$1"
  [ -f "$rc" ] || return 0
  grep -q '.local/bin' "$rc" && return 0
  printf '\n# Dev Manager\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$rc"
  echo "PATH updated in $rc"
}
register "$HOME/.bashrc"
register "$HOME/.zshrc"
register "$HOME/.profile"
echo "Installed: $BIN_DIR/dm"
echo "Restart your terminal or run: export PATH=\"$HOME/.local/bin:\$PATH\""
