# nomac-ios

A Codex skill for visually testing a native iOS app on a temporary [NoMac simulator](https://nomac.app/docs/simulator). Codex chooses the next action from the screenshot and accessible labels. No recorded tap sequence or XCTest target is required.

> Example request
> Open the QA build. Add a list item called “Buy coffee”, leave the screen and come back. Check that it appears exactly once. Show me the evidence and stop the simulator.

## Install

Clone this repository into your user skills directory on the machine running Codex.

```sh
git clone https://github.com/mahmoudashraf93/nomac-ios.git "$HOME/.agents/skills/nomac-ios"
```

For a disposable cloud environment, install during setup or vendor the reviewed files under .agents/skills/nomac-ios in your project. Start a fresh session. Use Python 3.10+, Git and a POSIX terminal. No pip packages required.

## Review locally first

Run from your app's Git root. Replace the example project, shared scheme and source paths. Repeat --include for each source directory, resource folder or local package. The project directory is included automatically. Only tracked files are considered, using their current working contents.

```bash
skill="$HOME/.agents/skills/nomac-ios"
phone() { python3 -Bu "$skill/scripts/simulator.py" "$@"; }
inputs=(--project Example.xcodeproj --scheme Example --include Example)
phone check "${inputs[@]}" --list-files
```

Check is offline. Review the printed manifest and file contents. Name and pattern checks miss some secrets. A fingerprint binds the reviewed manifest to the upload, including timestamps. Use a dedicated QA scheme with safe endpoints. This skill does not configure authentication or switch backends.

## Run a paid session

Supply NOMAC_API_KEY at runtime through your secret manager, preferably as a managed HTTP credential restricted to nomac.app. Permit HTTPS to that host. Keep credentials out of the repository, shell history and prompt. Builds and UI interactions are processed remotely and can appear in recordings.

For a requested run with source upload authorized, follow the [task budget in SKILL.md](SKILL.md). No budget prompt is needed through US$3.00 total, including retries. Run in a persistent terminal. Replace FINGERPRINT with the check output. The example requests a 20 US cent session cap. The helper accepts 2–100 cents and passes the cap to the provider. Check current pricing first.

```bash
phone credits
phone start "${inputs[@]}" --reviewed FINGERPRINT --cents 20 --output "$(mktemp -d)/screens"
```

At the phone prompt, use one command at a time.

| Command | Effect |
| --- | --- |
| look | Read labels and save another screenshot |
| act tap "Add" | Tap a label |
| act tap @120,240 | Tap in screen points |
| act swipe up | Scroll |
| act type hello | Enter synthetic text |
| rebuild FINGERPRINT | Sync reviewed changes and rebuild after another check |
| stop | Request shutdown and report the charge |

The prompt exits after six idle minutes. If interrupted, verify shutdown in the [dashboard](https://nomac.app/dash/simulators). A lost network connection can prevent cleanup.

## Scope

Supports a shared scheme under an .xcodeproj, Debug builds and an iPhone. Workspace-only schemes, Pods, symlinks, provisioning files and custom sign-in adapters are outside this example. Archives over 8 MiB require --storage-host with a verified exact upload hostname and network access. Never forward the API credential to storage.

Run `python3 -B -m unittest discover -s tests` for offline tests. The generic version has not been validated against a paid session. Independent project, unaffiliated with NoMac.
