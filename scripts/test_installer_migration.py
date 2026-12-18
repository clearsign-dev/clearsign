"""Check migration inputs without building installers or touching the registry."""
import json
import tomllib
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path


TAURI = Path(__file__).resolve().parents[1] / "desktop" / "src-tauri"
CONFIG = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
BUNDLE = CONFIG["bundle"]


class InstallerMigration(unittest.TestCase):
    def test_desktop_identity(self):
        self.assertEqual(CONFIG["productName"], "Taldoko")
        self.assertEqual(CONFIG["identifier"], "com.anticsdecoded.clearsign")
        cargo = tomllib.loads((TAURI / "Cargo.toml").read_text(encoding="utf-8"))
        self.assertEqual(CONFIG.get("mainBinaryName", cargo["package"]["name"]), "clearsign-desktop")

    def test_window_fits_the_available_work_area(self):
        window, = CONFIG["app"]["windows"]
        self.assertIs(window.get("preventOverflow"), True)
        self.assertIs(window.get("center"), True)
        self.assertIs(window.get("resizable"), True)
        self.assertNotIn("x", window)
        self.assertNotIn("y", window)
        self.assertLessEqual(window["minWidth"], 360)
        self.assertLessEqual(window["minHeight"], 360)

    def test_desktop_menu_category(self):
        self.assertEqual(BUNDLE["category"], "Utility")

    def test_wix_preserves_clearsign_upgrade_family(self):
        expected = uuid.uuid5(uuid.NAMESPACE_DNS, "ClearSign.exe.app.x64")
        self.assertEqual(uuid.UUID(BUNDLE["windows"]["wix"]["upgradeCode"]), expected)

    def test_msi_stops_before_the_rename_and_does_not_run_user_commands(self):
        wix = BUNDLE["windows"]["wix"]
        self.assertEqual(wix["fragmentPaths"], ["migration.wxs"])
        self.assertEqual(wix["componentGroupRefs"], ["TaldokoMigrationChecks"])
        ns = "{http://schemas.microsoft.com/wix/2006/wi}"
        fragment = ET.parse(TAURI / wix["fragmentPaths"][0]).getroot().find(ns + "Fragment")
        self.assertEqual(fragment.find(ns + "ComponentGroup").get("Id"), wix["componentGroupRefs"][0])
        self.assertEqual({item.tag for item in fragment.iter()}, {ns + tag for tag in (
            "Fragment", "ComponentGroup", "Upgrade", "UpgradeVersion", "Condition",
            "Property", "RegistrySearch")})
        upgrade = fragment.find(ns + "Upgrade")
        self.assertEqual(uuid.UUID(upgrade.get("Id")), uuid.UUID(wix["upgradeCode"]))
        version, = upgrade.findall(ns + "UpgradeVersion")
        self.assertEqual(version.attrib, {
            "Minimum": "0.0.0", "IncludeMinimum": "yes", "Maximum": "0.1.8",
            "IncludeMaximum": "no", "OnlyDetect": "yes", "Property": "TALDOKO_LEGACY_MSI",
        })
        checks = {item.text.strip() for item in fragment.findall(ns + "Condition")}
        self.assertEqual(checks, {
            "Installed OR NOT TALDOKO_LEGACY_MSI",
            "Installed OR NOT (TALDOKO_LEGACY_SETUP OR TALDOKO_CURRENT_SETUP)",
        })
        for name, product in (("LEGACY", "ClearSign"), ("CURRENT", "Taldoko")):
            prop = fragment.find(f"{ns}Property[@Id='TALDOKO_{name}_SETUP']")
            self.assertEqual(prop.get("Secure"), "yes")
            self.assertEqual(prop.get("Hidden"), "yes")
            searches = prop.findall(ns + "RegistrySearch")
            self.assertCountEqual((item.get("Name") for item in searches),
                                  ("MainBinaryName", "UninstallString"))
            for search in searches:
                self.assertEqual(search.get("Root"), "HKCU")
                self.assertEqual(search.get("Key"),
                                 rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{product}")
                self.assertEqual(search.get("Type"), "raw")
                self.assertEqual(search.get("Win64"), "yes")

    def test_release_checks_msi_and_preserves_installed_setup(self):
        release = (TAURI.parents[1] / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("FROM `LaunchCondition`", release)
        self.assertIn("Installed OR NOT TALDOKO_LEGACY_MSI", release)
        self.assertIn("Installed OR NOT (TALDOKO_LEGACY_SETUP OR TALDOKO_CURRENT_SETUP)", release)
        self.assertIn("TALDOKO_LEGACY_MSI''", release)
        start = release.index('throw "NSIS install failed:')
        end = release.index('throw "NSIS uninstall failed:', start)
        probe = release[start:end]
        self.assertIn("$blockedInstall.ExitCode -ne 1603", probe)
        self.assertIn("Windows setup already manages this reviewer", probe)
        self.assertIn(".Hash -ne $before", probe)
        self.assertIn("Test-Path $nsisKey", probe)

    def test_windows_installers_preserve_the_prebundle_app(self):
        release = (TAURI.parents[1] / ".github/workflows/release.yml").read_text(encoding="utf-8")
        build = release.split("- name: Build the application", 1)[1].split("\n      - name:", 1)[0]
        self.assertIn('if [[ "$RUNNER_OS" == "Windows" ]]', build)
        compile_at = build.index("npm run build -- --no-bundle -- --locked")
        digest_at = build.index('sha256sum "$app"')
        bundle_at = build.index("npm run bundle:windows")
        self.assertLess(compile_at, digest_at)
        self.assertLess(digest_at, bundle_at)
        self.assertIn('>> "$GITHUB_ENV"', build)
        package = json.loads((TAURI.parent / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["scripts"]["bundle:windows"],
                         "tauri bundle --bundles msi,nsis --no-binary-patching --no-sign")
        self.assertNotIn("tauri-plugin-updater", (TAURI / "Cargo.toml").read_text(encoding="utf-8"))
        probe = release.split("function Assert-ReleaseSignature(", 1)[1]
        self.assertIn("$env:TALDOKO_WINDOWS_APP_SHA256 -cnotmatch '^[0-9a-f]{64}$'", probe)
        self.assertIn("(Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $env:TALDOKO_WINDOWS_APP_SHA256", probe)
        for folder in ("msiDestination", "destination"):
            path = f'"${folder}/clearsign-desktop.exe"'
            self.assertLess(probe.index("Assert-ApplicationBytes " + path),
                            probe.index("node desktop/installed-smoke.mjs " + path))

    def test_debian_replaces_the_published_package(self):
        deb = BUNDLE["linux"]["deb"]
        for field in ("conflicts", "replaces"):
            self.assertIn("clear-sign", deb[field])

    def test_nsis_checks_msi_before_reinstall_and_before_silent_writes(self):
        family = BUNDLE["windows"]["wix"]["upgradeCode"].upper()
        hook = TAURI / BUNDLE["windows"]["nsis"]["installerHooks"]
        early = hook.read_text(encoding="utf-8").split("!macro NSIS_HOOK_PREINSTALL")[0]
        self.assertIn(f'!define TALDOKO_MSI_FAMILY "{{{family}}}"', early)
        self.assertIn("Page custom TaldokoMsiPage\nFunction TaldokoMsiPage\n"
                      "  Call TaldokoRequireNoMsi\n  Abort", early)
        self.assertIn('Section "-Taldoko MSI check"\n  Call TaldokoRequireNoMsi\nSectionEnd', early)
        self.assertIn('MsiEnumRelatedProductsW(w "${TALDOKO_MSI_FAMILY}", i 0, i 0, w .r1)', early)
        self.assertIn("IfErrors taldoko_msi_error\n  StrCmp $0 259 taldoko_msi_clear\n"
                      "  StrCmp $0 0 taldoko_msi_found", early)
        self.assertIn("taldoko_msi_error:\n    SetErrorLevel 1603", early)
        self.assertIn("taldoko_msi_found:\n    SetErrorLevel 1638", early)
        self.assertIn("IfSilent taldoko_msi_stop", early)
        for option in ("/P", "/UPDATE"):
            self.assertIn(f'${{GetOptions}} $CMDLINE "{option}" $0\n    IfErrors 0 taldoko_msi_stop', early)
        self.assertIn("taldoko_msi_stop:\n    Quit", early)
        # The template declares these variables after including the hook.
        self.assertNotRegex(early, r"\$(?:PassiveMode|UpdateMode)\b")

    def test_legacy_registration_can_start_with_no_uninstall_key(self):
        release = (TAURI.parents[1] / ".github/workflows/release.yml").read_text(encoding="utf-8")
        start = release.index("Check that NSIS stops on a previous per-user registration")
        probe = release[start:release.index("      - name:", start)]
        # A clean hosted profile can be missing even the parent. Only that
        # parent may be created recursively. Never force the old app key.
        self.assertIn("if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted')", probe)
        self.assertIn(r'$old = "$key\ClearSign"', probe)
        self.assertIn('if (-not (Test-Path -LiteralPath $key)) {\n'
                      '            New-Item -Path $key -Force | Out-Null\n          }', probe)
        create = probe.index("New-Item -Path $old | Out-Null")
        self.assertLess(probe.index("(Test-Path $old)"), create)
        self.assertLess(probe.index("New-Item -Path $key"), create)
        self.assertNotIn("New-Item -Path $old -Force", probe)
        self.assertIn("$test.ExitCode -ne 1638", probe)
        self.assertIn("Remove-Item -LiteralPath $old", probe)
        self.assertNotIn("Remove-Item -LiteralPath $key", probe)

    def test_release_keeps_other_apps_webview_policies(self):
        release = (TAURI.parents[1] / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn('if (-not (Test-Path -LiteralPath $policy)) {\n'
                      '            New-Item -Path $policy -Force | Out-Null\n          }', release)
        self.assertIn('Set-ItemProperty -Path $policy -Name $appName -Value $previousValue', release)
        self.assertIn('Remove-ItemProperty -Path $policy -Name $appName', release)

    def test_installed_msi_blocks_both_setup_modes_before_uninstall(self):
        release = (TAURI.parents[1] / ".github/workflows/release.yml").read_text(encoding="utf-8")
        start = release.index("Start-Process msiexec.exe -ArgumentList $arguments")
        end = release.index("Start-Process msiexec.exe -ArgumentList '/x'", start)
        probe = release[start:end]
        self.assertIn("foreach ($mode in 'S', 'P')", probe)
        self.assertIn('::Start($installer[0].FullName, "/$mode /D=$blocked")', probe)
        self.assertIn("$probe.ExitCode -ne 1638", probe)
        self.assertIn("Test-Path $blocked", probe)
        self.assertIn(".Hash -ne $before", probe)

    def test_nsis_guard_is_read_only_and_quiet_when_unattended(self):
        nsis = BUNDLE["windows"]["nsis"]
        self.assertEqual(nsis["installMode"], "currentUser")
        self.assertEqual(nsis["installerHooks"], "installer-hooks.nsh")
        source = (TAURI / nsis["installerHooks"]).read_text(encoding="utf-8")
        self.assertIn(r'Software\Microsoft\Windows\CurrentVersion\Uninstall\ClearSign"', source)
        body = source.split("!macro NSIS_HOOK_PREINSTALL", 1)[1].split("!macroend", 1)[0]
        lines = [s.strip() for s in body.splitlines() if s.strip() and not s.lstrip().startswith(";")]
        allowed = {"Push", "Pop", "ReadRegStr", "StrCmp", "IfSilent", "MessageBox",
                   "SetErrorLevel", "Quit", "ClearErrors"}
        for line in lines:
            if not line.endswith(":"):
                self.assertIn(line.split()[0], allowed)
        for field in ("MainBinaryName", "UninstallString"):
            self.assertIn('ReadRegStr $0 HKCU "${TALDOKO_LEGACY_KEY}" "' + field + '"', lines)
        self.assertIn('StrCmp $0 "clearsign-desktop.exe" taldoko_legacy_found', lines)
        self.assertIn('StrCmp $0 "" taldoko_legacy_done', lines)
        start = lines.index("taldoko_legacy_found:")
        self.assertEqual(lines[start + 1:start + 4], [
            "IfSilent taldoko_legacy_stop",
            "StrCmp $PassiveMode 1 taldoko_legacy_stop",
            "StrCmp $UpdateMode 1 taldoko_legacy_stop",
        ])
        self.assertEqual([s for s in lines if s.startswith("MessageBox ")], [lines[start + 4]])
        self.assertEqual(lines[start + 5:start + 8], [
            "taldoko_legacy_stop:", "SetErrorLevel 1638", "Quit",
        ])


if __name__ == "__main__":
    unittest.main()
