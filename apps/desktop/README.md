# InvestKitchen Windows Desktop

The desktop host mounts the same Svelte screens as `apps/web`. The browser uses same-origin HTTP, while the desktop uses a restricted Tauri IPC transport to its own Windows Python child service. Both paths use the API and review/approval storage in `protocol/v1`.

## Local source build

Run these commands from the product checkout on Windows with Python 3.11+, Node 22, Rust and a Tauri-compatible Windows linker and WebView2 installed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r protocol/v1/deployment/requirements-local-web.txt
Push-Location apps/web
npm ci
npm run build
Pop-Location
Push-Location apps/desktop
npm ci
npm run check
node --test tests/local-investkitchen-client.test.mjs
npm run tauri -- build --debug --no-bundle
Pop-Location
.\apps\desktop\src-tauri\target\debug\investkitchen-desktop.exe
```

On first launch, create a passphrase for the local `local` user and sign in. The profile is created in the product application's local data directory, outside Git. The host owns a loopback-only child service and closes its lifetime pipe on exit. Restart opens the same profile and requires login; port selection is automatic. The local Python environment and web build are discovered in this checkout, so a source build should be launched from the repository root. A packaged installer and bundled Python runtime are future release work.

The UI supports the current product web first-use paths, including signed market import, interest, manual account review, sources and thesis versions. Model/mentor/Whisper and the former Analyst counter-review runner are optional external integrations. The desktop does not execute private research scripts or reuse the old Analyst profile. Those legacy screens and source remain available in the independent Analyst consumer pending feature-level integration. Product data stays in the new profile and approved server methods.

Register a trusted market publisher while the desktop is stopped, using the existing [local web CLI](../../docs/local-web-windows.ko.md). Key management, live data and operations are independently authorized.

## Headless synthetic validation

```powershell
npm install --prefix dist/windows-web-browser --no-save playwright-core@1.66.0
node apps/desktop/tests/native_webview.mjs apps/desktop/src-tauri/target/debug/investkitchen-desktop.exe .venv/Scripts/python.exe dist/windows-web-browser/node_modules/playwright-core/index.mjs
```

The test uses a debug-only hidden WebView2 window, random passphrase and isolated temporary profile, and exercises IPC, persistence and restart without the user's active profile. The debug test exit and profile override are unavailable in release builds.
