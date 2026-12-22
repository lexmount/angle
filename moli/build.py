"""Build a moli-angle archive from the checked-out ANGLE revision."""

import argparse
import gzip
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile


GN_VERSION = "5550ba0f4053c3cbb0bff3d60ded9d867b6fa371"  # DEPS
GN_SHA256 = {
    "linux-amd64": "be32d9e5a79d52145baf22f83a5e4aa83724d6bdcdf53370fa00e5eba45596fa",
    "linux-arm64": "bbd8bab058398a005d240c09c17ce0af4fab69ae8d022a40ac7d0a218681de73",
    "mac-amd64": "68c9ad9456dd93090c39134781833ee7865d19627541cb9ba9003aeea9ce4e26",
    "mac-arm64": "2e55c4f65ce690fef9c03af8abe2b76e01e0017fc040c2d7529c089abbe48309",
    "windows-amd64": "c10f4622abd995a1c070e46b0df8bbe7b83278b9ff2b05ae8245dabf7cb02b8c",
}
SUBMODULES = """
build buildtools testing tools/clang tools/rust tools/win
third_party/jsoncpp third_party/abseil-cpp third_party/libdrm/src third_party/spirv-headers/src
third_party/spirv-tools/src third_party/vulkan-deps third_party/vulkan-headers/src
third_party/vulkan-loader/src third_party/vulkan-tools/src
third_party/vulkan-utility-libraries/src third_party/vulkan_memory_allocator
third_party/zlib third_party/spirv-cross/src
""".split()
OUT = Path("out/Moli")


def fetch_gn(host):
    url = f"https://chrome-infra-packages.appspot.com/dl/gn/gn/{host}/+/git_revision:{GN_VERSION}"
    with urllib.request.urlopen(url, timeout=120) as response:
        package = response.read()
    if hashlib.sha256(package).hexdigest() != GN_SHA256[host]:
        raise ValueError(f"GN checksum mismatch for {host}")
    gn = OUT / ("gn.exe" if os.name == "nt" else "gn")
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        gn.write_bytes(archive.read(gn.name))
    gn.chmod(0o755)
    return gn


def prepare(target_cpu):
    subprocess.run(["git", "submodule", "update", "--init", "--depth", "1",
                    "--jobs", "6", "--", *SUBMODULES], check=True)
    Path("build/config/gclient_args.gni").write_text(
        "generate_location_tags = false\ncheckout_angle_mesa = false\n"
        "checkout_angle_internal = false\ncheckout_angle_restricted_traces = false\n"
    )
    # GN computes the PE timestamp from this file on Windows.
    Path("build/util/LASTCHANGE.committime").write_bytes(
        subprocess.check_output(["git", "log", "-1", "--format=%ct"])
    )
    args = Path("moli/args.gn").read_text()
    if target_cpu:
        args += f'target_cpu = "{target_cpu}"\n'
    if sys.platform == "linux":
        args += "is_clang = false\n"
    else:
        subprocess.run([sys.executable, "tools/clang/scripts/update.py"], check=True)
        args += "is_clang = true\n"
    if sys.platform == "darwin":
        args += 'use_system_xcode = true\nmac_deployment_target = "13.0"\n'
    if os.name == "nt":
        os.environ["DEPOT_TOOLS_WIN_TOOLCHAIN"] = "0"
        # The Vulkan loader has a Windows resource. Follow the rc_win hook in DEPS.
        rc = Path("build/toolchain/win/rc/win/rc.exe")
        key = rc.with_suffix(".exe.sha1").read_text().strip()
        url = f"https://storage.googleapis.com/chromium-browser-clang/rc/{key}"
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != "903769d98df8a005c79d52d7089fe34f23c0b7ada4cd0c42b6063526a5593e6a":
            raise ValueError("Resource compiler checksum mismatch")
        rc.write_bytes(data)
        # Cargo's MSVC target links the dynamic CRT by default.
        config = Path("build/config/BUILDCONFIG.gn")
        config.write_text(config.read_text().replace("win:default_crt", "win:dynamic_crt"))
    (OUT / "args.gn").write_text(args)


def package(target):
    archive = OUT / "obj" / ("moli_angle.lib" if os.name == "nt" else "libmoli_angle.a")
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    with archive.open("rb") as src, gzip.GzipFile(dist / f"moli-angle-{target}.gz", "wb", mtime=0) as dst:
        shutil.copyfileobj(src, dst)
    with (dist / "NOTICE.txt").open("wb") as dst:
        for directory in [".", "src/common/third_party/xxhash", *SUBMODULES]:
            for path in sorted(Path(directory).glob("LICENSE*")):
                for license_file in sorted(path.glob("*")) if path.is_dir() else [path]:
                    dst.write(f"\n---- {license_file.as_posix()} ----\n".encode())
                    dst.write(license_file.read_bytes())


def main():
    system = {"linux": "linux", "darwin": "mac", "win32": "windows"}[sys.platform]
    machine = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64",
               "aarch64": "arm64"}[platform.machine().lower()]
    host = f"{system}-{machine}"
    # GN and the compiler run on the host. Only the archive uses the target ABI.
    cross = {"linux-amd64": {"armv7": "arm"}, "windows-amd64": {"arm64": "arm64"}}
    targets = cross.get(host, {})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=targets, help="cross-compile for this architecture")
    arch = parser.parse_args().arch
    OUT.mkdir(parents=True, exist_ok=True)
    gn = fetch_gn(host)
    prepare(targets.get(arch))
    subprocess.run([gn, "gen", OUT], check=True)
    target = json.loads(subprocess.check_output(
        [gn, "desc", OUT, "//:moli_angle", "--format=json"]
    ))["//:moli_angle"]
    for prop in ["libs", "frameworks", "outputs"]:
        print(prop, target.get(prop, []), flush=True)
    subprocess.run(["ninja", "-C", OUT, "-j", str(min(24, os.cpu_count() or 2)),
                    "moli_angle"], check=True)
    package(f"{system}-{arch or machine}")


if __name__ == "__main__":
    main()
