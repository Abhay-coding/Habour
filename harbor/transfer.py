"""Offline recovery kits for clean Harbor installations."""

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from harbor.engine import Engine, checksum, write
from harbor.storage import linked


def inventory(root):
    files = {}
    for item in root.iterdir():
        if linked(item) or os.path.ismount(item):
            raise ValueError("Linked files and nested mounts cannot be transferred")
        if item.is_dir():
            files[item.name + "/"] = None
            for child, digest in inventory(item).items():
                files[item.name + "/" + child] = digest
        elif item.is_file():
            files[item.name] = checksum(item)
        else:
            raise ValueError("Unexpected special file")
    return files


def copy_verified(src, dest):
    before = inventory(src)
    shutil.copytree(src, dest, symlinks=True)
    if inventory(dest) != before:
        raise ValueError("Copy changed during transfer")


def check_kit(kit):
    metadata = json.loads((kit / "manifest.json").read_text("utf8"))
    data = kit / "data"
    if metadata["version"] != 1 or linked(data) or inventory(data) != metadata["files"]:
        raise ValueError("Recovery kit failed verification")
    return metadata


def transfer(op, home, kit):
    if op not in ("backup", "verify", "restore") or home.is_symlink() or kit.is_symlink():
        raise ValueError("Use a direct directory path and a supported operation")
    home, kit = home.resolve(), kit.resolve()
    if home == kit or home in kit.parents or kit in home.parents:
        raise ValueError("Use separate locations")
    if op == "verify":
        return check_kit(kit)
    target = kit if op == "backup" else home
    if target.exists():
        raise FileExistsError("Choose a new destination")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "stage"
        if op == "backup":
            if linked(home / "state.json") or not (home / "Library").is_dir():
                raise ValueError("Expected an initialized internal library")
            state = json.loads((home / "state.json").read_text("utf8"))
            state.update(auth={}, incidents={}, links={})
            # Another computer has its own key, networks and public address.
            for name in ("server_id", "wifi", "away"):
                state.pop(name, None)
            data = stage / "data"
            data.mkdir(parents=True, mode=0o700)
            write(data / "state.json", state)
            for name in ("Library", ".harbor-history", "catalog", "projects"):
                source = home / name
                if linked(source) or os.path.ismount(source):
                    raise ValueError("External storage must be backed up separately")
                if source.exists():
                    copy_verified(source, data / name)
            apps = {}
            engine = Engine(data)
            for folder in engine.root.iterdir():
                if not folder.is_dir() or not engine.active(folder.name):
                    continue
                latest = max(
                    folder.glob("snap-*/manifest.json"),
                    key=lambda f: f.stat().st_mtime_ns,
                    default=None,
                )
                if not latest:
                    raise ValueError(f"Back up {folder.name} in Apps first")
                engine.verify(latest.parent)
                apps[folder.name] = latest.parent.name
                # Container identities and running state belong to the old host.
                (folder / "current.json").unlink()
            write(
                stage / "manifest.json",
                dict(version=1, files=inventory(data), apps=apps),
            )
            meta = check_kit(stage)
        else:
            meta = check_kit(kit)
            copy_verified(kit / "data", stage)
            if inventory(stage) != meta["files"]:
                raise ValueError("Restore verification failed")
        stage.chmod(0o700)
        stage.rename(target)
        return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "verify", "restore"])
    parser.add_argument("kit", type=Path)
    parser.add_argument(
        "--home", type=Path, default=Path(os.getenv("HARBOR_HOME", ".harbor"))
    )
    args = parser.parse_args()
    if os.getenv("HARBOR_MOUNT") and args.operation != "verify":
        parser.error("Only internal libraries are supported")
    if os.name == "posix":
        os.umask(0o077)
    meta = transfer(args.operation, args.home, args.kit)
    print(f"Verified {len(meta['files'])} entries")
    for app, snapshot in meta["apps"].items():
        print(f"Apps → {app} → Restore → {snapshot}")


if __name__ == "__main__":
    main()
