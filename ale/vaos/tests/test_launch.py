"""Unit tests for the vAOS launcher helpers (no VM, no Docker needed)."""

import importlib.util
import logging
import pathlib
import re
import sys
import types

import pytest

LAUNCH_PY = pathlib.Path(__file__).resolve().parents[1] / "docker" / "launch.py"


@pytest.fixture(scope="module")
def launch():
    # launch.py imports the vrnetlab common library at module level; a stub is
    # enough for the static helpers tested here.
    stub = types.ModuleType("vrnetlab")
    stub.VM = object
    stub.VR = object
    saved = sys.modules.get("vrnetlab")
    sys.modules["vrnetlab"] = stub
    try:
        spec = importlib.util.spec_from_file_location("vaos_launch", LAUNCH_PY)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if saved is None:
            del sys.modules["vrnetlab"]
        else:
            sys.modules["vrnetlab"] = saved
    return module


def console(*lines):
    return "\r\n".join(lines).encode()


def test_clean_snapshot(launch):
    buf = console(
        "os1-> show configuration snapshot",
        "! Chassis:",
        'system name "os1"',
        "",
        "! VLAN:",
        "vlan 1 admin-state enable",
        "",
        "os1-> ",
    )
    assert launch.VAOS_vm._extract_snapshot(buf) == (
        '! Chassis:\nsystem name "os1"\n\n! VLAN:\nvlan 1 admin-state enable\n'
    )


def test_async_lines_are_dropped(launch):
    buf = console(
        "-> show configuration snapshot",
        "! VLAN:",
        "+++ Link 1/1/4 operationally up",
        "Sat Oct 31 14:02:19 : vcmNi thread INFO message:",
        "vlan 1 admin-state enable",
        "-> ",
    )
    assert launch.VAOS_vm._extract_snapshot(buf) == "! VLAN:\nvlan 1 admin-state enable\n"


def test_async_message_inside_a_line_is_rejoined(launch):
    buf = console(
        "-> show configuration snapshot",
        "! SPB-ISIS:",
        "spb+++ Link 1/1/1 operationally up",
        " isis admin-state enable",
        "-> ",
    )
    assert launch.VAOS_vm._extract_snapshot(buf) == "! SPB-ISIS:\nspb isis admin-state enable\n"


def test_output_stops_at_the_prompt(launch):
    buf = console(
        "os1-> show configuration snapshot",
        "vlan 1 admin-state enable",
        "os1->",
        "write memory flash-synchro",
    )
    assert launch.VAOS_vm._extract_snapshot(buf) == "vlan 1 admin-state enable\n"


class Console:
    """Serial console of a switch: users, first password change, slow AAA."""

    PROMPT = b"\r\n-> "
    LOGIN = b"\r\ncmm login: "

    def __init__(self, password, must_change=False, refused=(), not_ready=0):
        self.password = password
        self.must_change = must_change
        self.refused = refused
        self.not_ready = not_ready
        self.tried = []
        self.step, self.user, self.out = "user", None, b""

    def write(self, data):
        text = data.decode().rstrip("\r")
        self.out += getattr(self, "on_" + self.step)(text) or b""

    def expect(self, patterns, timeout=None):
        # like vrnetlab: the text after the match is lost
        out, self.out = self.out, b""
        for index, pattern in enumerate(patterns):
            match = re.search(pattern, out)
            if match:
                return index, match, out
        return -1, None, out

    def on_user(self, text):
        if not text:
            return self.LOGIN
        self.user, self.step = text, "password"
        return text.encode() + b"\r\nPassword: "

    def on_password(self, text):
        self.tried.append((self.user, text))
        self.step = "user"
        if self.not_ready or self.user != "admin" or text != self.password:
            self.not_ready = max(0, self.not_ready - 1)
            return (
                b"\r\nAuthentication failure : Invalid login name or password"
                b"\r\nLogin incorrect" + self.LOGIN
            )
        if self.must_change:
            self.step = "current"
            return (
                b"\r\nMon Dec 28 12:30:08 : AAA Switch-Warning WARN message:"
                b"\r\n+++ WARNING! Admin user authentication using default password."
                b"\r\nPassword policy mismatch, please change password."
                b"\r\nEnter current password: "
            )
        self.step = "cli"
        return b"\r\nWelcome" + self.PROMPT

    def on_current(self, text):
        assert text == self.password
        self.step = "new"
        return b"\r\nEnter new password: "

    def on_new(self, text):
        if text in self.refused:
            return b"\r\nEnter new password: "
        self.new, self.step = text, "retype"
        return b"\r\nRetype new password: "

    def on_retype(self, text):
        assert text == self.new
        self.password, self.must_change, self.step = text, False, "cli"
        return b"\r\nWelcome" + self.PROMPT

    def on_cli(self, text):
        return self.PROMPT


@pytest.fixture
def login(launch, monkeypatch):
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: None)

    def run(console, username="admin", password="Switch@123"):
        vm = object.__new__(launch.VAOS_vm)
        vm.logger = logging.getLogger("test")
        vm.tn = console
        return vm._login(username, password)

    return run


def test_login_with_the_configured_password(login):
    console = Console("Switch@123")
    assert login(console)
    assert console.tried == [("admin", "Switch@123")]


def test_first_login_changes_the_factory_password(login):
    console = Console("switch", must_change=True)
    assert login(console)
    assert console.step == "cli"
    assert console.password == "Switch@123"
    assert console.tried == [("admin", "Switch@123"), ("admin", "switch")]


def test_first_login_sets_another_configured_password(login):
    console = Console("switch", must_change=True)
    assert login(console, password="Another@456")
    assert console.password == "Another@456"


@pytest.mark.parametrize(
    "console", [Console("Switch@123", not_ready=5), Console("switch", True, not_ready=5)]
)
def test_login_is_retried_until_aaa_is_ready(login, console):
    assert login(console)
    assert console.password == "Switch@123"


def test_password_refused_by_the_policy(login):
    console = Console("switch", must_change=True, refused=("weak",))
    with pytest.raises(RuntimeError, match="password policy"):
        login(console, password="weak")


def test_factory_password_as_configured_password(login):
    with pytest.raises(RuntimeError, match="another value"):
        login(Console("switch", must_change=True), password="switch")


def test_factory_password_is_only_for_admin(login):
    console = Console("switch", must_change=True)
    assert not login(console, username="other")
    assert ("other", "switch") not in console.tried


def test_factory_password_without_a_change_request(login, caplog):
    console = Console("switch")
    assert login(console)
    assert console.password == "switch"
    assert "still has its factory password" in caplog.text


def test_factory_password_configured_on_an_older_image(login):
    console = Console("switch")
    assert login(console, password="switch")
    assert console.tried == [("admin", "switch")]
