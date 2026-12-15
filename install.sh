#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ! python3 -c 'import tkinter' 2>/dev/null; then
    echo 'Installing Tkinter…'; sudo apt-get install -y python3-tk
fi
if ! command -v dosbox >/dev/null && ! command -v dosbox-x >/dev/null && ! command -v dosbox-staging >/dev/null; then
    echo 'Installing DOSBox…'; sudo apt-get install -y dosbox
fi
app="$HOME/.local/share/floppy-archive-explorer/app"
mkdir -p "$app" "$HOME/.local/bin" "$HOME/.local/share/applications"
install -m 644 explorer.py fat12.py session.py archive_index.py capture_health.py health_ui.py historical.py platform_support.py emulator_profiles.py emulator_ui.py box86.py content_index.py recovery.py dos_backup.py advanced_ui.py catalog.py catalog_ui.py machine_profiles.py machine_ui.py collections_model.py catalog_store.py migration.py groups.py collection_browser.py collection_ui.py group_ui.py appearance.py dialog_layout.py boot_library.py boot_ui.py "$app/"
cat > "$HOME/.local/bin/floppy-archive-explorer" <<'EOF'
#!/bin/sh
exec python3 "$HOME/.local/share/floppy-archive-explorer/app/explorer.py" "$@"
EOF
chmod +x "$HOME/.local/bin/floppy-archive-explorer"
# Desktop spec requires absolute executable path; avoid shell expansion in Exec.
python3 - <<'PY'
from pathlib import Path
home=Path.home(); executable=str(home/'.local/bin/floppy-archive-explorer').replace('\\','\\\\').replace('"','\\"').replace('%','%%')
p=home/'.local/share/applications/floppy-archive-explorer.desktop'
p.write_text('[Desktop Entry]\nType=Application\nName=Floppy Archive Explorer\nComment=Browse and run preserved floppy disks\nExec="'+executable+'" %f\nIcon=media-floppy\nTerminal=false\nCategories=Utility;Emulator;\n')
PY
printf '\nInstalled. Start Floppy Archive Explorer from the application menu or run:\n  %s\n' "$HOME/.local/bin/floppy-archive-explorer"
