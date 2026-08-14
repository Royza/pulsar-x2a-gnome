# Contributing

Contributions that improve Pulsar X2A Custom Mouse support are welcome.

## Before opening an issue

- Confirm whether the mouse is connected as `3554:f507` (wired) or
  `3554:f508` (wireless receiver).
- Run `pulsar-battery --settings-json` and note whether it succeeds.
- Do not post USB serial numbers, usernames, home-directory paths, hostnames,
  or unrelated system logs.
- Remove unrelated USB devices and personal data from diagnostic output.

## Development setup

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e .
```

Run checks before submitting a pull request:

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile pulsar_battery/*.py
node --check --input-type=module \
  < gnome-extension/pulsar-x2a@bazzite.local/extension.js
```

## Hardware protocol changes

Protocol changes require extra care because incorrect writes can leave mouse
buttons unusable until restored.

- Keep reads and writes narrowly scoped.
- Validate ranges before constructing a report.
- Include the correct checksum.
- Read the changed record back and verify it.
- Avoid destructive hardware tests in automated CI.
- Document the exact mouse model, connection mode, and USB ID used for testing.

## Pull requests

Keep pull requests focused. Explain the user-facing effect, hardware tested,
and checks performed. Never commit captures or logs containing personal or
machine-identifying information.
