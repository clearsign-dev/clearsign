# Moving from ClearSign to Taldoko

Close the old app first. Use the same installer type and a verified, newer
download. Keep the old installer for rollback. These are migration instructions.
Native upgrades and rollback still need testing.

## Upgrade

- **Windows MSI** — Run the newer MSI. It keeps ClearSign’s upgrade code.
  If you start the setup EXE instead, it stops with code `1638` when Windows
  Installer lists either product in that family. If setup cannot check the
  family, it stops with `1603`. Check Installed apps and use the MSI.
  Check the destination if you previously chose a custom folder. If both
  products remain in Installed apps, stop and check which installer you used.
- **Windows setup EXE (NSIS)** — Use the Windows account that installed
  ClearSign. Uninstall ClearSign through Installed apps and leave the option
  to delete app data unchecked. Then run Taldoko setup. A legacy per-user
  registration blocks setup with exit code `1638`, including in silent mode.
  If ClearSign is missing from Installed apps, check the original installer
  and account before proceeding. Do not delete registry keys or folders.
- **macOS** — Quit ClearSign. Move only the old `ClearSign.app` from Applications
  to the Trash, then drag `Taldoko.app` there from the DMG. The two names share
  a bundle identifier. Keep one copy in Applications and refresh any Dock shortcut.
- **Debian** — Install the new local package with `apt install ./Taldoko_VERSION_amd64.deb`
  using the actual filename and normal package management permissions. Review
  the proposed removal of `clear-sign`. Both packages own `/usr/bin/clearsign-desktop`.
  Stop if unrelated packages would be removed.
- **AppImage** — Switch your launcher to the new file. If using portable mode,
  keep any adjacent `.home` or `.config` directories paired with the new filename.

The app keeps its existing storage identity. Check your theme and any older
local reviews before using **Forget**. New reviews stay in memory. Storage
access depends on the platform and profile.

## Rollback

Quit Taldoko. Use the normal uninstaller or package manager to remove the new
version, keeping app data. On macOS move only the new app out of Applications.
Reinstall the verified prior release in its original format, or switch back
to the previous AppImage and its profile. Avoid forced downgrades or running
both copies together. An older version may save reviews to disk again.

## Release checks

Use disposable machines and public examples. Keep published installers
unchanged. The checks below need no signing credentials. From the repository
root, after the desktop job installs its locked dependencies, run

```sh
set -eu
python3 -IBS scripts/test_installer_migration.py -v
(cd desktop && ./node_modules/.bin/tauri inspect wix-upgrade-code)
```

The override must match the ClearSign UUID below. Tauri also prints a different
default derived from Taldoko. The normal Windows build in `desktop/`,
`npm run build -- -- --locked`, compiles the hook relative to `src-tauri/`.
When updating Tauri, recheck its [WiX code](https://github.com/tauri-apps/tauri/blob/tauri-cli-v2.12.0/crates/tauri-bundler/src/bundle/windows/msi/mod.rs)
and [NSIS template](https://github.com/tauri-apps/tauri/blob/tauri-cli-v2.12.0/crates/tauri-bundler/src/bundle/windows/nsis/installer.nsi),
including the passive and update flags.

### Windows

After packaging, check the actual MSI in a separate PowerShell step. Open
the Windows Installer database read-only before starting any installation.

```powershell
$ErrorActionPreference = 'Stop'
$bundle = 'desktop/src-tauri/target/release/bundle'
$msi = @(Get-ChildItem "$bundle/msi/*.msi")
if ($msi.Count -ne 1) { throw 'Expected one MSI' }
$wi = New-Object -ComObject WindowsInstaller.Installer
$db = $wi.OpenDatabase($msi[0].FullName, 0)
$view = $db.OpenView('SELECT `Value` FROM `Property` WHERE `Property` = ''UpgradeCode''')
$view.Execute()
$row = $view.Fetch()
if (!$row -or [guid]($row.StringData(1)) -ne [guid]'39307e5e-aecf-5a06-8e57-7c43a8c69be7') {
  throw 'Unexpected MSI upgrade family'
}
$view.Close()
```

For the NSIS refusal, use a disposable Windows profile with WebView2, the
verified ClearSign 0.1.7 setup EXE already installed for that user and no
Taldoko installation. Run as that user in a step with a two-minute timeout.
No synthetic registry entries are needed. For this older EXE check, the template
may create an empty destination before calling the preinstall hook.

```powershell
$ErrorActionPreference = 'Stop'
$exe = @(Get-ChildItem 'desktop/src-tauri/target/release/bundle/nsis/*.exe')
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall'
$dest = Join-Path $env:TEMP 'taldoko-guard'
$old = Get-ItemProperty "$key\ClearSign"
if ($exe.Count -ne 1 -or (Test-Path $dest) -or (Test-Path "$key\Taldoko") -or
    $old.MainBinaryName -ne 'clearsign-desktop.exe') {
  throw 'Check the legacy profile and installer'
}
$oldApp = Join-Path $old.InstallLocation $old.MainBinaryName
$before = (Get-FileHash -LiteralPath $oldApp -Algorithm SHA256).Hash
$p = Start-Process -FilePath $exe[0].FullName -ArgumentList '/S', "/D=$dest" -Wait -PassThru
if ($p.ExitCode -ne 1638 -or (Test-Path "$dest\clearsign-desktop.exe") -or
    (Test-Path "$key\Taldoko") -or !(Test-Path "$key\ClearSign") -or
    (Get-FileHash -LiteralPath $oldApp -Algorithm SHA256).Hash -ne $before) {
  throw 'Expected a blocked installation with ClearSign intact'
}
```

The Windows job also tries the EXE with `/S` and `/P` while the new MSI
is installed. Both must return `1638` before creating the target directory
or registering the EXE. The MSI executable must keep its hash and its normal
uninstall must still succeed. On Tauri updates, confirm the hook include
still precedes the reinstall page and the first install section.

Also check a clean NSIS install and an MSI upgrade separately. Confirm one
installed product and one working launcher. Test theme continuity and removal
of legacy history before running `installed-smoke.mjs`, which resets storage.

### macOS and Linux

Check the mounted DMG’s actual app name and bundle ID before copying it.
In the macOS step, after collecting the single `apps` entry, run

```bash
set -eu
test "${apps[0]##*/}" = Taldoko.app
test "$(plutil -extract CFBundleIdentifier raw "${apps[0]}/Contents/Info.plist")" = \
  "$(node -p 'require("./desktop/src-tauri/tauri.conf.json").identifier')"
```

Before installing the Debian package, inspect its control fields.

```bash
set -eu
packages=(desktop/src-tauri/target/release/bundle/deb/*.deb)
test "${#packages[@]}" -eq 1
test "$(dpkg-deb -f "${packages[0]}" Package)" = taldoko
for field in Conflicts Replaces; do
  test "$(dpkg-deb -f "${packages[0]}" "$field")" = clear-sign
done
```
