#!/usr/bin/env python3
"""Build PCM ZIP + repository metadata for local testing and tagged releases.

Local dev defaults:
    python tools/build_pcm.py
    python tools/build_pcm.py --install

Release usage:
    python tools/build_pcm.py --tag v1.2.10 --github-repo owner/repo --output-dir .
"""

import argparse
import copy
import hashlib
import json
import os
import shutil
import time
import zipfile
from typing import Dict, Iterable, Optional, Tuple

SCHEMA_URL = "https://go.kicad.org/pcm/schemas/v1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, "src", "kicad_jlcimport")
METADATA_PATH = os.path.join(ROOT, "metadata.json")
DIST_DIR = os.path.join(ROOT, "dist")
RESOURCES_DIR = os.path.join(ROOT, "resources")


def _normalize_tag(tag: str) -> str:
    if tag.startswith("refs/tags/"):
        return tag[len("refs/tags/") :]
    return tag


def _version_from_tag(tag: str) -> str:
    normalized = _normalize_tag(tag)
    return normalized[1:] if normalized.startswith("v") else normalized


def _json_bytes(doc: Dict) -> bytes:
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _read_metadata(path: str) -> Dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path: str, doc: Dict) -> None:
    with open(path, "wb") as handle:
        handle.write(_json_bytes(doc))


def _iter_source_files(src_dir: str, prefix: str = "plugins") -> Iterable[Tuple[str, str]]:
    for dirpath, dirnames, filenames in os.walk(src_dir):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for filename in filenames:
            if filename.endswith((".pyc", ".pyo")):
                continue
            full_path = os.path.join(dirpath, filename)
            rel_path = os.path.relpath(full_path, src_dir)
            if rel_path == "icon.png":
                continue
            yield full_path, os.path.join(prefix, rel_path)


def _build_ipc_plugin_json(metadata_doc: Dict) -> bytes:
    """Build KiCad 9/10/11 IPC plugin.json manifest."""
    manifest = {
        "$schema": "https://go.kicad.org/api/schemas/v1",
        "identifier": metadata_doc.get("identifier", "com.github.jvanderberg.kicad-jlcimport"),
        "name": metadata_doc.get("name", "JLCImport"),
        "description": metadata_doc.get("description", "Import components from JLCPCB/SZLCSC"),
        "runtime": {
            "type": "python",
            "min_version": "3.10",
        },
        "actions": [
            {
                "identifier": "import",
                "name": "JLCImport",
                "description": "Import components from JLCPCB / 立创商城",
                "scopes": ["pcb", "schematic"],
                "entrypoint": "ipc_entry.py",
                "show-button": True,
                "icons-light": ["icon.png"],
                "icons-dark": ["icon.png"],
            }
        ],
    }
    return _json_bytes(manifest)


# KiCad's bundled Python already provides wxPython; keep requirements lightweight
# so PCM virtual-env creation does not time out downloading large binary wheels.
_IPC_REQUIREMENTS_TXT = b"kicad-python>=0.8.0\n"


def _kicad_3rdparty_plugins(kicad_ver: Optional[str] = None) -> str:
    """Return the KiCad 3rdparty plugins directory for the current platform."""
    from kicad_jlcimport.kicad.library import _detect_kicad_version, _kicad_data_base

    base = _kicad_data_base()
    ver = kicad_ver or _detect_kicad_version()
    return os.path.join(base, ver, "3rdparty", "plugins", "com_github_jvanderberg_kicad-jlcimport")


def _release_metadata(template: Dict, version: str) -> Dict:
    metadata_doc = copy.deepcopy(template)
    versions = metadata_doc.get("versions")
    if not isinstance(versions, list) or len(versions) == 0:
        raise ValueError("metadata.json must include at least one entry in versions[]")
    metadata_doc["versions"][0]["version"] = version
    return metadata_doc


def _get_pcm_icon_data() -> bytes:
    """Return 64x64 PNG bytes for KiCad PCM metadata icon.

    KiCad Plugin and Content Manager specifies resources/icon.png to be 64x64.
    If resources/icon_64.png exists, it is used directly.
    Otherwise, if PIL is available, resources/icon.png is resized to 64x64.
    """
    icon_64_path = os.path.join(RESOURCES_DIR, "icon_64.png")
    if os.path.isfile(icon_64_path):
        with open(icon_64_path, "rb") as handle:
            return handle.read()

    icon_path = os.path.join(RESOURCES_DIR, "icon.png")
    if not os.path.isfile(icon_path):
        return b""

    try:
        import io

        from PIL import Image
        img = Image.open(icon_path)
        if img.size != (64, 64):
            img_resized = img.resize((64, 64), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img_resized.save(buf, format="PNG")
            return buf.getvalue()
    except Exception:
        pass

    with open(icon_path, "rb") as handle:
        return handle.read()


def _make_runtime_metadata(template_metadata: Dict, base_version: str, runtime: str) -> Dict:
    """Create a metadata.json dict tailored for a specific runtime ('swig' or 'ipc').

    KiCad PCM version strings must match ``^\\d{1,4}(\\.\\d{1,4}(\\.\\d{1,6})?)?$``
    (at most 3 numeric parts) and be unique per package.
    - SWIG targets KiCad 8.0–10.99 with *base_version* (e.g. '2.0.0').
    - IPC targets KiCad 11.0+ with ``major.minor.(patch+1000)`` (e.g. '2.0.1000').
    """
    meta = copy.deepcopy(template_metadata)
    entry = meta["versions"][0]
    if runtime == "ipc":
        parts = base_version.split(".")
        while len(parts) < 3:
            parts.append("0")
        ipc_version = f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1000}"
        entry["version"] = ipc_version
        entry["kicad_version"] = "11.0"
        entry.pop("kicad_version_max", None)
        entry["runtime"] = "ipc"
    else:
        entry["version"] = base_version
        entry["kicad_version"] = "8.0"
        entry["kicad_version_max"] = "10.99"
        entry["runtime"] = "swig"
    return meta


def _build_pcm_zip(
    zip_path: str, metadata_path: str, metadata_doc: Dict = None, runtime: str = "swig"
) -> int:
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    install_size = 0

    effective_meta = copy.deepcopy(metadata_doc if metadata_doc is not None else _read_metadata(metadata_path))

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        metadata_bytes = _json_bytes(effective_meta)
        zf.writestr("metadata.json", metadata_bytes)
        install_size += len(metadata_bytes)

        pcm_icon_bytes = _get_pcm_icon_data()
        if pcm_icon_bytes:
            zf.writestr("resources/icon.png", pcm_icon_bytes)
            install_size += len(pcm_icon_bytes)

        toolbar_icon_path = os.path.join(RESOURCES_DIR, "icon_toolbar.png")
        if os.path.isfile(toolbar_icon_path):
            zf.write(toolbar_icon_path, "plugins/icon.png")
            install_size += os.path.getsize(toolbar_icon_path)

        if runtime == "ipc":
            plugin_json_bytes = _build_ipc_plugin_json(effective_meta)
            zf.writestr("plugins/plugin.json", plugin_json_bytes)
            install_size += len(plugin_json_bytes)

            zf.writestr("plugins/requirements.txt", _IPC_REQUIREMENTS_TXT)
            install_size += len(_IPC_REQUIREMENTS_TXT)

            ipc_entry_path = os.path.join(SRC_DIR, "ipc_entry.py")
            if os.path.isfile(ipc_entry_path):
                zf.write(ipc_entry_path, "plugins/ipc_entry.py")
                install_size += os.path.getsize(ipc_entry_path)

            for full_path, archive_path in _iter_source_files(SRC_DIR, prefix=os.path.join("plugins", "kicad_jlcimport")):
                zf.write(full_path, archive_path)
                install_size += os.path.getsize(full_path)
        else:
            for full_path, archive_path in _iter_source_files(SRC_DIR):
                zf.write(full_path, archive_path)
                install_size += os.path.getsize(full_path)

    return install_size


def _build_packages_json_multi(release_metadata: Dict, version_entries: list) -> Dict:
    """Build packages.json containing one or more runtime version entries."""
    package_doc = copy.deepcopy(release_metadata)
    package_doc.pop("$schema", None)
    package_doc["versions"] = version_entries
    return {"$schema": SCHEMA_URL, "packages": [package_doc]}


def _build_packages_json(
    release_metadata: Dict,
    version: str,
    download_url: str,
    zip_size: int,
    install_size: int,
    zip_sha256: str,
) -> Dict:
    versions = release_metadata.get("versions")
    first_version = copy.deepcopy(versions[0]) if isinstance(versions, list) and versions else {}
    first_version["version"] = version
    first_version["download_url"] = download_url
    first_version["download_sha256"] = zip_sha256
    first_version["download_size"] = zip_size
    first_version["install_size"] = install_size
    return _build_packages_json_multi(release_metadata, [first_version])


def _build_resources_zip(resources_zip_path: str, package_identifier: str) -> bool:
    os.makedirs(os.path.dirname(resources_zip_path), exist_ok=True)
    pcm_icon_bytes = _get_pcm_icon_data()
    if not pcm_icon_bytes:
        return False

    with zipfile.ZipFile(resources_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(os.path.join(package_identifier, "icon.png"), pcm_icon_bytes)

    return True


def _build_repository_json(
    release_metadata: Dict,
    packages_url: str,
    packages_sha256: str,
    update_timestamp: int,
    resources_ref: Optional[Dict] = None,
) -> Dict:
    author = release_metadata.get("author")
    if not isinstance(author, dict):
        raise ValueError("metadata.json must include an author object")
    maintainer = {"name": author.get("name", "Unknown")}
    contact = author.get("contact")
    if isinstance(contact, dict) and contact:
        maintainer["contact"] = contact
    repository_name = f"{release_metadata.get('name', 'KiCad Add-ons')} Repository"
    repository_doc = {
        "$schema": SCHEMA_URL,
        "name": repository_name,
        "maintainer": maintainer,
        "packages": {
            "url": packages_url,
            "sha256": packages_sha256,
            "update_timestamp": update_timestamp,
        },
    }
    if resources_ref:
        repository_doc["resources"] = resources_ref
    return repository_doc


def _install(zip_path: str, kicad_ver: Optional[str] = None) -> str:
    """Extract the PCM ZIP's ``plugins/`` payload into KiCad's 3rdparty plugins directory."""
    dest = _kicad_3rdparty_plugins(kicad_ver)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if not name.startswith("plugins/") or name.endswith("/"):
                continue
            rel = name[len("plugins/") :]
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build PCM ZIP and repository metadata")
    parser.add_argument("--tag", default=None, help="Release tag (example: v1.2.10)")
    parser.add_argument("--version", default=None, help="Version override (default: metadata.json version)")
    parser.add_argument("--github-repo", default=None, help="GitHub repo in owner/name format")
    parser.add_argument("--download-url", default=None, help="Override download URL in packages.json")
    parser.add_argument("--packages-url", default=None, help="Override packages URL in repository.json")
    parser.add_argument("--resources-url", default=None, help="Override resources URL in repository.json")
    parser.add_argument("--zip-name", default=None, help="Override generated ZIP filename")
    parser.add_argument("--output-dir", default=DIST_DIR, help="Directory for generated assets")
    parser.add_argument("--metadata", default=METADATA_PATH, help="Path to metadata.json template")
    parser.add_argument(
        "--runtime",
        choices=["swig", "ipc", "both"],
        default="swig",
        help="Plugin runtime: 'swig' (KiCad 8-10), 'ipc' (KiCad 11+), or 'both' (dual-entry packages.json)",
    )
    parser.add_argument(
        "--kicad-ver",
        default=None,
        help="Target KiCad version directory for --install (e.g. 10.0, 11.0; default: auto-detect)",
    )
    parser.add_argument("--install", action="store_true", help="Install generated ZIP into KiCad's 3rdparty dir")
    parser.add_argument(
        "--print-install-dir", action="store_true", help="Print KiCad plugin install directory and exit"
    )
    args = parser.parse_args()

    if args.print_install_dir:
        print(_kicad_3rdparty_plugins())
        return

    tag = _normalize_tag(args.tag) if args.tag else None
    template_metadata = _read_metadata(args.metadata)
    default_version = template_metadata["versions"][0]["version"]
    version = args.version or (_version_from_tag(tag) if tag else default_version)

    runtimes = ["ipc", "swig"] if args.runtime == "both" else [args.runtime]
    version_entries = []
    built_zips = []

    for rt in runtimes:
        if args.zip_name and len(runtimes) == 1:
            zip_name = args.zip_name
        elif tag:
            suffix = "-ipc" if rt == "ipc" else ""
            zip_name = f"JLCImport{suffix}-{tag}.zip"
        else:
            zip_name = "JLCImport-ipc-dev.zip" if rt == "ipc" else "JLCImport-dev.zip"
        zip_path = os.path.join(args.output_dir, zip_name)

        meta_rt = _make_runtime_metadata(template_metadata, version, rt)
        install_size = _build_pcm_zip(zip_path, args.metadata, meta_rt, runtime=rt)
        zip_size = os.path.getsize(zip_path)
        zip_sha256 = _sha256_file(zip_path)

        if args.download_url and len(runtimes) == 1:
            download_url = args.download_url
        elif tag and args.github_repo:
            download_url = f"https://github.com/{args.github_repo}/releases/download/{tag}/{zip_name}"
        else:
            download_url = f"http://localhost:8000/{zip_name}"

        entry = copy.deepcopy(meta_rt["versions"][0])
        entry["download_url"] = download_url
        entry["download_sha256"] = zip_sha256
        entry["download_size"] = zip_size
        entry["install_size"] = install_size
        version_entries.append(entry)
        built_zips.append((rt, zip_path, download_url))

    release_metadata = copy.deepcopy(template_metadata)
    packages_doc = _build_packages_json_multi(release_metadata, version_entries)
    packages_path = os.path.join(args.output_dir, "packages.json")
    _write_json(packages_path, packages_doc)

    packages_sha256 = _sha256_file(packages_path)
    if args.packages_url:
        packages_url = args.packages_url
    elif tag and args.github_repo:
        packages_url = f"https://github.com/{args.github_repo}/releases/latest/download/packages.json"
    else:
        packages_url = "http://localhost:8000/packages.json"

    update_timestamp = int(time.time())
    resources_zip_path = os.path.join(args.output_dir, "resources.zip")
    resources_ref = None
    if _build_resources_zip(resources_zip_path, release_metadata["identifier"]):
        if args.resources_url:
            resources_url = args.resources_url
        elif args.github_repo:
            resources_url = f"https://github.com/{args.github_repo}/releases/latest/download/resources.zip"
        elif args.packages_url and "/" in args.packages_url:
            resources_url = f"{args.packages_url.rsplit('/', 1)[0]}/resources.zip"
        else:
            resources_url = "http://localhost:8000/resources.zip"
        resources_ref = {
            "url": resources_url,
            "sha256": _sha256_file(resources_zip_path),
            "update_timestamp": update_timestamp,
        }

    repository_doc = _build_repository_json(
        release_metadata=release_metadata,
        packages_url=packages_url,
        packages_sha256=packages_sha256,
        update_timestamp=update_timestamp,
        resources_ref=resources_ref,
    )
    repository_path = os.path.join(args.output_dir, "repository.json")
    _write_json(repository_path, repository_doc)

    print("Prepared PCM assets:")
    for _, zp, _ in built_zips:
        print(f"  {zp}")
    print(f"  {packages_path}")
    print(f"  {repository_path}")
    if resources_ref:
        print(f"  {resources_zip_path}")
    print(f"Version: {version}")
    for rt, _, durl in built_zips:
        print(f"Download URL ({rt}): {durl}")
    print(f"Packages URL in repository.json: {packages_url}")

    if args.install:
        target_zip = built_zips[-1][1]
        dest = _install(target_zip, kicad_ver=args.kicad_ver)
        print(f"Installed to: {dest}")
        print("Restart KiCad to load the updated plugin.")


if __name__ == "__main__":
    main()
