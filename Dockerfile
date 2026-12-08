# syntax=docker/dockerfile:1
FROM python:3.12-slim

ARG TARGETARCH
RUN python3 -m pip install --no-cache-dir "PyYAML==6.0.2"

# Helm binaries and checksums from https://github.com/helm/helm/releases/tag/v3.15.3
RUN python3 - <<'PY'
import hashlib
import io
import os
from pathlib import Path
import tarfile
from urllib.request import urlopen

arch = os.environ["TARGETARCH"]
checksums = {
    "amd64": "ad871aecb0c9fd96aa6702f6b79e87556c8998c2e714a4959bf71ee31282ac9c",
    "arm64": "bd57697305ba46fef3299b50168a34faa777dd2cf5b43b50df92cca7ed118cce",
}
if arch not in checksums:
    raise SystemExit(f"Unsupported Helm architecture: {arch}")

platform = f"linux-{arch}"
with urlopen(f"https://get.helm.sh/helm-v3.15.3-{platform}.tar.gz", timeout=60) as response:
    archive = response.read()
if hashlib.sha256(archive).hexdigest() != checksums[arch]:
    raise SystemExit("Helm archive checksum mismatch")

with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
    with package.extractfile(f"{platform}/helm") as binary:
        helm = Path("/usr/local/bin/helm")
        helm.write_bytes(binary.read())
helm.chmod(0o755)
PY

COPY cozy-package-images.py /usr/local/bin/cozy-package-images.py
ENV HOME=/tmp
WORKDIR /tmp
USER 65532:65532
ENTRYPOINT ["python3", "/usr/local/bin/cozy-package-images.py", "--output", "-"]
