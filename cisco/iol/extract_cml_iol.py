
#!/usr/bin/env python3
"""Extract Cisco IOL binaries and .iourc from CML image archives."""

import argparse
import json
import os
import re
import struct
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

BINARIES = {
    "router": "x86_64_crb_linux-adventerprisek9-ms",
    "l2": "x86_64_crb_linux_l2-adventerprisek9-ms",
}


def copy_member(archive, member, destination):
    source = archive.extractfile(member)
    if source is None:
        raise ValueError(f"Cannot read archive member: {member.name}")

    with source, open(destination, "wb") as output:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            output.write(chunk)


def validate_elf(path):
    with open(path, "rb") as file:
        header = file.read(20)

    if len(header) < 20 or header[:4] != b"\x7fELF":
        raise ValueError("Extracted executable is not an ELF file")

    if header[4] != 2 or header[5] != 1:
        raise ValueError("Expected a 64-bit little-endian ELF executable")

    machine = struct.unpack("<H", header[18:20])[0]
    if machine != 62:
        raise ValueError(f"Expected x86-64 ELF (machine 62), got {machine}")


def extract(archive_path, kind, output_dir):
    expected = BINARIES[kind]
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=output_dir) as temporary:
        temporary = Path(temporary)
        binary_tmp = temporary / "iol.bin"
        iourc_tmp = temporary / ".iourc"

        found_binary = False
        found_iourc = False

        with tarfile.open(archive_path, "r:*") as outer:
            try:
                manifest_file = outer.extractfile("manifest.json")
            except KeyError:
                manifest_file = None

            if manifest_file is None:
                raise ValueError(
                    "Archive has no manifest.json; unsupported CML archive layout"
                )

            with manifest_file:
                manifests = json.load(manifest_file)

            if not manifests or not isinstance(manifests[0].get("Layers"), list):
                raise ValueError("Invalid Docker image manifest")

            layers = manifests[0]["Layers"]

            for layer in layers:
                if not re.fullmatch(r"blobs/sha256/[0-9a-f]{64}", layer):
                    raise ValueError(f"Unexpected layer path: {layer}")

                layer_stream = outer.extractfile(layer)
                if layer_stream is None:
                    raise ValueError(f"Missing image layer: {layer}")

                with layer_stream:
                    with tarfile.open(fileobj=layer_stream, mode="r|*") as inner:
                        for member in inner:
                            if not member.isfile():
                                continue

                            name = PurePosixPath(member.name).name

                            if name == ".iourc" and not found_iourc:
                                copy_member(inner, member, iourc_tmp)
                                found_iourc = True

                            if name == expected and not found_binary:
                                copy_member(inner, member, binary_tmp)
                                found_binary = True

                            if found_binary and found_iourc:
                                break

                if found_binary and found_iourc:
                    break

        if not found_binary:
            raise ValueError(
                f"Could not find expected executable {expected!r}"
            )

        if not found_iourc:
            raise ValueError("Could not find .iourc in the CML image layers")

        validate_elf(binary_tmp)

        os.chmod(binary_tmp, 0o755)
        os.chmod(iourc_tmp, 0o600)

        os.replace(binary_tmp, output_dir / "iol.bin")
        os.replace(iourc_tmp, output_dir / ".iourc")

    print(f"Extracted {kind} executable and .iourc into {output_dir}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--kind", choices=BINARIES, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    extract(args.archive, args.kind, args.output_dir)


if __name__ == "__main__":
    main()
