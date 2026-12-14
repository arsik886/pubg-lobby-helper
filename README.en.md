# PUBG Lobby Helper

**PUBG stuck loading the lobby after the intro?** If the Steam version reaches the lobby over a VPN but stalls on a direct connection, this Windows tool can check whether another address for each lobby service works on your network.

[Download ZIP](https://github.com/arsik886/pubg-lobby-helper/archive/refs/heads/main.zip) · [Русская инструкция](README.md) · [Read the code](pubg_lobby.py) · [Report an issue](https://github.com/arsik886/pubg-lobby-helper/issues/new)

> Start with **`Check.cmd`**. This read-only test runs without elevation. The console messages are in Russian. A successful check confirms connectivity to three services. It cannot verify your account, matchmaking or in-game performance.

## Quick start

1. Use Windows 10 or 11 x64, PUBG: BATTLEGROUNDS installed via Steam and [64-bit Python 3.11 or newer](https://www.python.org/downloads/windows/). The tool was tested with Python 3.12 and needs no third-party packages.
2. Extract the entire ZIP. Keep the files together. Read the source and the short command files before running them.
3. Sign into Steam and finish any updates. Close PUBG. If you can use a direct connection, disconnect your VPN and stop Zapret. The helper specifically detects Happ adapters and the winws and winws2 processes.
4. Double-click **`Check.cmd`**. Look for three successful checks and the message `Все три проверки пройдены`. No system changes are made.
5. Read the system changes below. Double-click **`Play.cmd`** as a normal user. Approve the Python elevation prompt only if you agree. The helper repeats the checks and starts PUBG through Steam. The game runs with your usual permissions.
6. Minimize the helper window. Leave it open until the game exits. Allow about 12 seconds for cleanup. If the game never starts, the helper times out after about 3½ minutes.

## What changes

The helper requests A records over HTTPS from Google Public DNS and Cloudflare. Those services see the requested domain names. Each PUBG server sees the connection from your network. The helper verifies TLS certificates and tests up to three candidate IPv4 addresses per hostname, keeping the first working one.

| PUBG hostname | Test |
| --- | --- |
| `prod-live-front.playbattlegrounds.com` | Follow the lobby version reference, read its HTML and download the main JavaScript bundle without executing it. |
| `prod-live-images.playbattlegrounds.com` | Check for a nonempty HTTPS response from the image service. |
| `prod-live-cfentry.playbattlegrounds.com` | Verify a WebSocket handshake on `/userproxy` and close the connection. |

Play mode runs a separate elevated Python helper. It checks for existing entries and backs up `%SystemRoot%\System32\drivers\etc\hosts` alongside the file as `hosts.pubg-<16 hex digits>.bak`. It reuses an identical verified backup. It temporarily adds three mappings to the system-wide hosts file, affecting **all applications** that resolve these names. Avoid editing hosts while playing.

The tool does not change adapter DNS settings, alter game files, install a service or driver, intercept match packets or request Steam credentials. The project collects no analytics. It does not choose a match server, guarantee lower ping or improve FPS.

## Recovery

After normal exit, the helper removes its marked block and keeps unrelated entries. After a power loss or forced exit, close PUBG and double-click **`Restore.cmd`**. Approve the Python prompt. Recovery works offline. A new play session also checks for leftover entries.

If the marked block is damaged, the tool stops. Compare the file with the backup and ask an administrator for help if needed. The helper uses `# BEGIN PUBG-LOBBY-HELPER-V1` and `# END PUBG-LOBBY-HELPER-V1`. Replacing the whole file with an older backup can discard other changes.

To uninstall, close the game, run `Restore.cmd` and remove the extracted folder. Backups remain next to hosts.

## Troubleshooting

- **Python missing** — check `py -3 --version` or `python --version` and confirm you installed 64-bit Python.
- **Network check failed** — retry later or test another connection. An update may have changed the lobby page format. Do not disable your antivirus or firewall.
- **Existing hosts entry or access denied** — ask the computer administrator. The helper refuses to overwrite an existing mapping.
- **Checks pass but the lobby still hangs** — check for maintenance, verify game files in Steam and see [PUBG Support](https://support.pubg.com/hc/en-us/articles/115001933693-Cannot-connect-to-the-game).
- **Other games** — only the Windows Steam edition of PUBG is supported. Launch and cleanup use Steam app ID `578080` and `TslGame.exe`. Fortnite, PUBG Mobile, consoles and the Epic Games Store version are outside the scope of this project.

Run `py -3 -B -m unittest -v test_lobby` in the extracted folder for offline tests. They use temporary files and simulated responses. For bug reports include the Windows and Python versions, failed step and error message. Remove personal data. Never upload your hosts file, backups, credentials or account details.

This is an unofficial community project, independent of KRAFTON, PUBG Studios and Valve. Compatibility with future lobby or anti-cheat updates is unknown.
