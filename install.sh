#!/bin/sh
# Installs Triage for the current user, or removes it with: ./install.sh --uninstall
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
data=${XDG_DATA_HOME:-$HOME/.local/share}
app=$data/triage/app
launcher=$HOME/.local/bin/triage
entry=$data/applications/triage.desktop
icon=$data/icons/hicolor/scalable/apps/triage.svg

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf -- "$app"
    rm -f -- "$launcher" "$entry" "$icon"
    echo "Removed. History in $data/triage and settings in ${XDG_CONFIG_HOME:-$HOME/.config}/triage were kept."
    exit 0
elif [ $# -gt 0 ]; then
    echo "Usage: ./install.sh [--uninstall]" >&2
    exit 2
fi

python=${PYTHON:-python3}
[ -x "$here/.venv/bin/python" ] && python=$here/.venv/bin/python
if ! "$python" -c 'import sys, psutil, PySide6.QtWidgets; assert sys.version_info >= (3, 11)' 2>/dev/null; then
    echo "Triage needs Python 3.11 or newer with psutil and PySide6. See README.md." >&2
    exit 1
fi
python=$("$python" -c 'import sys; print(sys.executable)')
if [ -e "$launcher" ] && ! grep -q "triage/app" "$launcher"; then
    echo "$launcher already exists and isn't from this script, so nothing was changed." >&2
    exit 1
fi

rm -rf -- "$app"
mkdir -p "$app" "$(dirname "$launcher")" "$(dirname "$entry")" "$(dirname "$icon")"
cp -R "$here/triage" "$app/"
cp "$here/packaging/triage.svg" "$icon"
cat > "$launcher" <<END
#!/bin/sh
PYTHONPATH="$app" exec "$python" -m triage "\$@"
END
chmod 755 "$launcher"
cat > "$entry" <<END
[Desktop Entry]
Type=Application
Name=Triage
Comment=Watch this computer's health and find out what's wrong with it
Exec="$launcher"
Icon=triage
Terminal=false
Categories=System;Monitor;
StartupWMClass=triage
END
echo "Installed. Open Triage from the app launcher, or run $launcher"
