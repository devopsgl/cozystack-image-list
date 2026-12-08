#!/usr/bin/env python3
"""List container image references from a published Cozystack packages artifact."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import yaml


REGISTRY = "https://ghcr.io"
PACKAGE = "cozystack/cozystack/cozystack-packages"
FLUX_LAYER = "application/vnd.cncf.flux.content.v1.tar+gzip"
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
NAME = r"[a-z0-9]+(?:[._-]+[a-z0-9]+)*"
HOST = r"[a-z0-9][a-z0-9.-]*(?::[0-9]+)?"
TAG = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
DIGEST = r"sha256:[a-f0-9]{64}"
IMAGE = re.compile(rf"(?:{HOST}/)?(?:{NAME}/)*{NAME}(?::{TAG})?(?:@{DIGEST})?")
TOKEN = re.compile(r"[^\s'\",;=<>\[\]{}()]+")
HELM_COMMENT = re.compile(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", re.DOTALL)
IMAGE_FIELD = re.compile(
    r"""^\s*(?:-\s*)?["']?([\w-]+)["']?\s*:\s*["']?([^\s"'#,{}\[\]]+)"""
)
SKIP_DIRS = {"tests", "test", "examples", ".github"}
SOURCE_SUFFIXES = {".yaml", ".yml", ".tpl", ".tag", ".sh", ".json"}


def download_package(version, destination):
    query = urlencode({"scope": f"repository:{PACKAGE}:pull"})
    with urlopen(f"{REGISTRY}/token?{query}", timeout=60) as response:
        token = json.load(response)["token"]

    def fetch(path):
        request = Request(
            f"{REGISTRY}/v2/{PACKAGE}/{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.oci.image.manifest.v1+json",
            },
        )
        return urlopen(request, timeout=60)

    with fetch(f"manifests/{version}") as response:
        manifest = json.load(response)
    layers = [layer for layer in manifest.get("layers", []) if layer.get("mediaType") == FLUX_LAYER]
    if len(layers) != 1 or not re.fullmatch(DIGEST, layers[0].get("digest", "")):
        raise ValueError("The OCI manifest must contain one digest-pinned Flux content layer")
    digest = layers[0]["digest"]

    with fetch(f"blobs/{digest}") as response, destination.open("wb") as archive:
        shutil.copyfileobj(response, archive)
    with destination.open("rb") as archive:
        actual = hashlib.file_digest(archive, "sha256").hexdigest()
    if digest != f"sha256:{actual}":
        raise ValueError("The downloaded package does not match its OCI digest")


def qualified(value):
    host, separator, _ = value.partition("/")
    return bool(separator and ("." in host or ":" in host or host == "localhost"))


def add_reference(refs, value):
    if not isinstance(value, str):
        return
    value = value.strip()
    if len(value) > 512 or not IMAGE.fullmatch(value) or re.fullmatch(DIGEST, value):
        return
    if not qualified(value):
        prefix = "docker.io/" if "/" in value else "docker.io/library/"
        value = prefix + value
    refs.add(value)


def is_image_field(key):
    return isinstance(key, str) and key.lower().endswith(("image", "imageref"))


def scan_text(content, refs):
    for line in HELM_COMMENT.sub("\n", content).splitlines():
        if line.lstrip().startswith("#"):
            continue
        field = IMAGE_FIELD.match(line)
        if field and is_image_field(field[1]) and any(c in field[2] for c in "/:@"):
            add_reference(refs, field[2])
        for match in TOKEN.finditer(line):
            value = match[0]
            if qualified(value) and any(c in value.rsplit("/", 1)[-1] for c in ":@"):
                add_reference(refs, value)


def scan_yaml(content, refs):
    try:
        for document in yaml.load_all(content, Loader=LOADER):
            global_values = document.get("global") if isinstance(document, dict) else None
            registry = global_values.get("registry") if isinstance(global_values, dict) else None
            default_registry = registry.get("address") if isinstance(registry, dict) else registry
            scan_values(document, refs, default_registry)
    except yaml.YAMLError:
        # Some package files contain embedded Helm templates. The text scan still sees literals.
        pass


def scan_values(document, refs, default_registry):
    pending = [document]
    visited = set()
    while pending:
        node = pending.pop()
        if not isinstance(node, (dict, list)) or id(node) in visited:
            continue
        visited.add(id(node))
        if isinstance(node, list):
            pending.extend(node)
            continue

        for key, value in node.items():
            if is_image_field(key) and isinstance(value, str) and any(c in value for c in "/:@"):
                add_reference(refs, value)
            if key in {"containers", "initContainers", "ephemeralContainers"} and isinstance(value, list):
                for container in value:
                    if isinstance(container, dict):
                        add_reference(refs, container.get("image"))
        pending.extend(node.values())

        repository = node.get("repository", node.get("imageRepository"))
        tag = node.get("tag", node.get("imageTag"))
        digest = node.get("digest", node.get("imageDigest"))
        registry = node.get("registry", node.get("imageRegistry", default_registry))
        if not isinstance(repository, str) or not (tag or digest):
            continue
        if not qualified(repository) and isinstance(registry, str) and registry:
            repository = f"{registry.rstrip('/')}/{repository}"
        elif "/" not in repository:
            continue
        last = repository.rsplit("/", 1)[-1]
        if tag and isinstance(tag, (str, int, float)) and ":" not in last and "@" not in last:
            repository += f":{tag}"
        if isinstance(digest, str) and re.fullmatch(DIGEST, digest) and "@" not in repository:
            repository += f"@{digest}"
        add_reference(refs, repository)


def scan_package(root, refs):
    for path in root.rglob("*"):
        if SKIP_DIRS.intersection(path.relative_to(root).parts) or not path.is_file():
            continue
        if path.suffix not in SOURCE_SUFFIXES and path.name != "Makefile":
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        scan_text(content, refs)
        if path.suffix == ".tag":
            add_reference(refs, content)
        elif path.suffix in {".yaml", ".yml", ".json"} and "{{" not in content:
            scan_yaml(content, refs)


def render_chart(chart, library):
    namespace = "tenant-inventory" if chart.parent.name == "apps" else "cozy-system"
    command = ["helm", "template", "image-inventory", str(chart), "-n", namespace, "--skip-tests"]
    options = {"capture_output": True, "encoding": "utf-8", "errors": "replace", "timeout": 60}
    try:
        result = subprocess.run(command, **options)
        dependency = chart / "charts" / "cozy-lib"
        if result.returncode and "cozy-lib" in result.stderr and library.is_dir() and not dependency.exists():
            shutil.copytree(library, dependency)
            result = subprocess.run(command, **options)
    except subprocess.TimeoutExpired:
        return chart, None, "Helm timed out"
    if result.returncode:
        reason = next((line for line in result.stderr.splitlines() if line.strip()), "Helm failed")
        return chart, None, reason
    return chart, result.stdout, None


def scan_charts(root, refs):
    charts = []
    for chart_file in sorted(root.glob("*/*/Chart.yaml")):
        if SKIP_DIRS.intersection(chart_file.relative_to(root).parts):
            continue
        metadata = yaml.load(chart_file.read_text(encoding="utf-8"), Loader=LOADER)
        if metadata.get("type") != "library":
            charts.append(chart_file.parent)

    library = root / "library" / "cozy-lib"
    failures = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for chart, content, error in pool.map(lambda chart: render_chart(chart, library), charts):
            if error:
                failures.append((chart.relative_to(root), error))
            else:
                scan_text(content, refs)
                scan_yaml(content, refs)
    print(f"Helm: {len(charts) - len(failures)}/{len(charts)} charts rendered", file=sys.stderr)
    for chart, error in failures:
        print(f"  {chart}: {error}", file=sys.stderr)


def write_list(output, refs):
    lines = (f"{ref}\n" for ref in sorted(refs))
    if output == Path("-"):
        sys.stdout.writelines(lines)
        return

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=output.parent, delete=False
    ) as temp:
        temporary_path = Path(temp.name)
        try:
            temp.writelines(lines)
            temp.close()
            temporary_path.replace(output)
        finally:
            temporary_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Images selected only at runtime or by other chart values may require additional inventory.",
    )
    parser.add_argument("version", help="Cozystack tag, for example v1.7.4")
    parser.add_argument(
        "-o", "--output", type=Path,
        help="Output file or '-' for stdout (default: cozystack-<version>-images.txt)",
    )
    parser.add_argument("--archive", type=Path, help="Read an already downloaded Flux content .tar.gz layer")
    parser.add_argument("--static-only", action="store_true", help="Scan package files without Helm")
    args = parser.parse_args()
    if not re.fullmatch(TAG, args.version):
        parser.error("version must be a valid OCI tag")
    if not args.static_only and not shutil.which("helm"):
        parser.error("Helm is required for rendering. Install it or specify --static-only.")

    output = args.output or Path(f"cozystack-{args.version}-images.txt")
    refs = set()
    try:
        with tempfile.TemporaryDirectory(prefix="cozy-package-images-") as temporary:
            work = Path(temporary)
            archive = args.archive
            if archive is None:
                archive = work / "packages.tar.gz"
                download_package(args.version, archive)
            root = work / "packages"
            root.mkdir()
            with tarfile.open(archive, "r:gz") as package:
                package.extractall(root, filter="data")
            scan_package(root, refs)
            if not args.static_only:
                scan_charts(root, refs)
            if not refs:
                raise ValueError("No image references found in the package")
            write_list(output, refs)
    except (OSError, ValueError, KeyError, tarfile.TarError, yaml.YAMLError) as error:
        parser.exit(1, f"Error: {error}\n")
    destination = "stdout" if output == Path("-") else output
    print(f"{len(refs)} unique image references written to {destination}", file=sys.stderr)


if __name__ == "__main__":
    main()
