"""Check dryer's R support on five popular CRAN libraries.

    python tools/r_libraries.py [DOWNLOAD-DIR]

Fetches ggplot2, dplyr, data.table, shiny, and rlang at the versions pinned
below, checks each archive's SHA-256, takes only the R files out of it, and runs
tools/r_parity.py on them. No package code is run. The exit status is 0 when
the only disagreements are the ones listed in NOT_R.
"""

from __future__ import annotations

import hashlib
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import r_parity  # noqa: E402

LIBRARIES = [
    ("ggplot2", "4.0.5", "2a851eb9cf3828a499dd9b4ed17691ace36b7cc6c1a06392398bd8e0aecb4da8"),
    ("dplyr", "1.2.1", "18d66fe2f24cda8b619c177326d39dd015229ab99695fa67d3fa31e4569390e0"),
    ("data.table", "1.18.6.1", "f2846f45fbbdfe886f05fa7489314a56ae0f3352ae5bc1070b0cdd4f44ffa1f5"),
    ("shiny", "1.16.1", "97583e91777f695c5db010cece9394613c47ad97962c1f38ba50237bfc569dd2"),
    ("rlang", "1.3.0", "80aa537d49e72265f443a15e8936128af583caa5e572086518b503cbf064279c"),
]
CRAN = "https://cloud.r-project.org/src/contrib"

# Files these packages ship that are not R, and that R refuses. The parity run
# checks that dryer warns about them; they are named so the count is explained.
NOT_R = {
    "shiny/inst/app_template/tests/testthat/test-shinytest2.R",
    "shiny/inst/app_template/app.R",
}


def fetch(name: str, version: str, digest: str, folder: Path) -> Path:
    archive = folder / f"{name}_{version}.tar.gz"
    if not archive.exists():
        # CRAN moves a version to Archive when the next one is released.
        for url in (f"{CRAN}/{archive.name}", f"{CRAN}/Archive/{name}/{archive.name}"):
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    archive.write_bytes(response.read())
                break
            except urllib.error.HTTPError:
                continue
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"{archive} does not match its pinned SHA-256")
    return archive


def unpack(archive: Path, folder: Path) -> None:
    with tarfile.open(archive) as tar:
        members = [item for item in tar if item.isfile() and item.name.endswith((".R", ".r"))]
        tar.extractall(folder, members=members, filter="data")


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        downloads = Path(argv[0]) if argv else Path(tmp) / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        source = Path(tmp) / "source"
        for name, version, digest in LIBRARIES:
            unpack(fetch(name, version, digest, downloads), source)
        status, results = r_parity.run([str(source)])
        rejected = {Path(result.path).relative_to(source.resolve()).as_posix() for result in results if result.rejected}
        for name, version, _ in LIBRARIES:
            mine = [result for result in results if f"/source/{name}/" in result.path]
            print(
                f"{name} {version}: {len(mine)} files, {sum(item.lines for item in mine)} lines, "
                f"{sum(item.trees for item in mine)} functions, "
                f"{sum(1 for item in mine if item.failures)} disagree"
            )
        if rejected != NOT_R:
            print(f"files R rejects changed: {sorted(rejected ^ NOT_R)}")
            return 1
        return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
