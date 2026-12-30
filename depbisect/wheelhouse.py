"""Filename-only inventory of local wheels; no archive reads or execution."""


def inventory(good, bad, directory, *, check_tags=False):
    """Return required pin records and their matching wheel filenames."""
    from .core import canonical
    try:
        from packaging.tags import sys_tags
        from packaging.utils import InvalidWheelFilename, parse_wheel_filename
        from packaging.version import InvalidVersion, Version
    except ImportError:
        raise ValueError("check-wheelhouse needs packaging; install depbisect-cli[pep440]") from None

    supported = set(sys_tags()) if check_tags else None
    found, compatible, ignored = {}, {}, []
    for path in sorted(directory.iterdir(), key=lambda entry: entry.name):
        if not path.name.lower().endswith(".whl"):
            continue
        if not path.is_file():
            ignored.append(path.name)
            continue
        try:
            name, version, _, tags = parse_wheel_filename(path.name)
        except InvalidWheelFilename:
            ignored.append(path.name)
            continue
        key = canonical(name), version
        found.setdefault(key, []).append(path.name)
        if supported is not None and not supported.isdisjoint(tags):
            compatible.setdefault(key, []).append(path.name)

    required = {}
    for side, pins in (("good", good), ("bad", bad)):
        for name, text in pins.items():
            try:
                version = Version(text)
            except InvalidVersion:
                raise ValueError(f"invalid PEP 440 version in {canonical(name)}=={text}") from None
            key = canonical(name), version
            entry = required.setdefault(key, {"name": key[0], "version": str(version), "snapshots": []})
            entry["snapshots"].append(side)

    entries = []
    for key, entry in sorted(required.items(), key=lambda pair: pair[0]):
        item = {**entry, "wheels": found.get(key, [])}
        if check_tags:
            item["compatible_wheels"] = compatible.get(key, [])
        entries.append(item)
    missing = [entry for entry in entries if not entry["wheels"]]
    report = {"required": entries, "missing": missing, "ignored_wheel_filenames": ignored,
              "note": "Wheel filename presence only; compatibility and integrity have not been verified."}
    if check_tags:
        report["incompatible"] = [entry for entry in entries if entry["wheels"] and not entry["compatible_wheels"]]
        report["note"] = "Checked filename tags for the running Python only. Wheel contents and integrity are unverified."
    return report
