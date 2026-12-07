#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Force the debug AND release builds to sign with the repo's fixed keystore.

Background: the workflow used to copy keystore/debug.keystore to
~/.android/debug.keystore and rely on AGP's implicit debug signing config.
In practice AGP ignored it and generated a fresh ephemeral keystore on
every runner (v14/v15/v16 all had different signatures), so updates
failed with INSTALL_FAILED_UPDATE_INCOMPATIBLE ("signature conflict").
This script wires explicit signingConfigs (debug + release) into the
generated android/app/build.gradle, both pointing at
android/app/debug.keystore (copied from keystore/debug.keystore by the
workflow), so every build is signed with the same key. Idempotent;
fails loudly if the patch cannot be applied.
"""
import re
import sys

GRADLE = "android/app/build.gradle"
KEYSTORE = "android/app/debug.keystore"

SIGNING_BLOCK = '''    signingConfigs {
        debug {
            storeFile file("debug.keystore")
            storePassword "android"
            keyAlias "androiddebugkey"
            keyPassword "android"
        }
        release {
            storeFile file("debug.keystore")
            storePassword "android"
            keyAlias "androiddebugkey"
            keyPassword "android"
        }
    }
'''

RELEASE_CONFIG = '''        release {
            storeFile file("debug.keystore")
            storePassword "android"
            keyAlias "androiddebugkey"
            keyPassword "android"
        }
'''

DEBUG_TYPE = '''        debug {
            signingConfig signingConfigs.debug
        }'''

RELEASE_SIGNING_LINE = "signingConfig signingConfigs.release"


def main() -> int:
    with open(GRADLE, encoding="utf-8") as f:
        text = f.read()

    # 1. signingConfigs：没有就整块插入（debug + release）；只有 debug 就补 release
    if "signingConfigs" not in text:
        m = re.search(r"^android[ \t]*\{[ \t]*$", text, re.M)
        if not m:
            print("patch_signing: no 'android {' block found", file=sys.stderr)
            return 1
        text = text[: m.end()] + "\n" + SIGNING_BLOCK + text[m.end():]
        print("patch_signing: signingConfigs block inserted (debug + release)")
    elif "signingConfigs.release" not in text:
        m = re.search(r"(signingConfigs[ \t]*\{[\s\S]*?)(\n    \}\n)", text)
        if not m:
            print("patch_signing: signingConfigs block end not found", file=sys.stderr)
            return 1
        text = text[: m.start(2)] + "\n" + RELEASE_CONFIG.rstrip("\n") + text[m.start(2):]
        print("patch_signing: release signingConfig inserted")
    else:
        print("patch_signing: release signingConfig already present, skipped")

    # 2. debug buildType（原有行为）
    if "signingConfigs.debug" not in text:
        m = re.search(r"^([ \t]*)buildTypes[ \t]*\{[ \t]*$", text, re.M)
        if not m:
            print("patch_signing: no 'buildTypes {' block found", file=sys.stderr)
            return 1
        text = text[: m.end()] + "\n" + DEBUG_TYPE + text[m.end():]
        print("patch_signing: debug buildType inserted")
    else:
        print("patch_signing: debug buildType already present, skipped")

    # 3. release buildType：在已有的 release { 块首行加 signingConfig
    if RELEASE_SIGNING_LINE not in text:
        m = re.search(r"^([ \t]*)buildTypes[ \t]*\{[ \t]*$", text, re.M)
        if not m:
            print("patch_signing: no 'buildTypes {' block found", file=sys.stderr)
            return 1
        m2 = re.search(r"^([ \t]*)release[ \t]*\{[ \t]*$", text[m.end():], re.M)
        if not m2:
            print("patch_signing: no 'release {' block in buildTypes", file=sys.stderr)
            return 1
        indent = m2.group(1) + "    "
        pos = m.end() + m2.end()
        text = text[:pos] + "\n" + indent + RELEASE_SIGNING_LINE + text[pos:]
        print("patch_signing: release buildType signingConfig inserted")
    else:
        print("patch_signing: release buildType already present, skipped")

    with open(GRADLE, "w", encoding="utf-8") as f:
        f.write(text)

    with open(KEYSTORE, "rb") as f:
        header = f.read(4)
    if not header:
        print("patch_signing: keystore file is empty", file=sys.stderr)
        return 1
    print("patch_signing: keystore present at", KEYSTORE)
    print("patch_signing: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
