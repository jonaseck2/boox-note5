"""The debloat list in device/epdcshim/module/service.sh must never remove a package the framework or Settings binds."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "device/epdcshim/module/service.sh").read_text()
PKGS = re.search(r'PKGS="\n(.*?)"', SRC, re.S).group(1).split()

CORE = {"com.android.phone", "com.android.providers.telephony", "com.android.providers.contacts",
        "com.android.providers.calendar", "com.android.mms.service", "com.android.carrierconfig",
        "com.android.contacts", "org.lineageos.lineageparts", "org.lineageos.lineagesettings",
        "me.phh.treble.app", "com.android.settings", "com.android.systemui", "com.android.launcher3",
        "org.lineageos.setupwizard", "com.android.vending", "com.google.android.gms"}


REPLACED = {r.split(":")[0] for r in re.search(r'REPLACE="\n(.*?)"', SRC, re.S).group(1).split()}


def test_never_removes_core_packages():
    assert not CORE & set(PKGS)
    assert not (CORE - {"com.android.contacts"}) & REPLACED   # Contacts only once Google Contacts is in


def test_aosp_apps_go_only_with_a_google_replacement():
    pairs = dict(r.split(":") for r in re.search(r'REPLACE="\n(.*?)"', SRC, re.S).group(1).split())
    assert pairs["com.android.contacts"] == "com.google.android.contacts"
    assert not set(pairs) & set(PKGS)


def test_removes_lineage_and_phone_apps():
    assert {"org.lineageos.jelly", "com.android.dialer", "com.android.messaging", "com.android.stk"} <= set(PKGS)


def test_service_runs_it():
    assert "\ndebloat &\n" in SRC
