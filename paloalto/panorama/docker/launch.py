#!/usr/bin/env python3
"""vrnetlab launcher for the Palo Alto Panorama virtual appliance (KVM image).

Based on paloalto/pan/launch.py. Differences that matter for Panorama:
  * system disk on virtio, 16 vCPU / 32 GB, -cpu host; override with PANORAMA_SMP /
    PANORAMA_MEMORY (MB) / PANORAMA_CPU. QEMU_SMP / QEMU_MEMORY / QEMU_CPU are ignored.
  * a sparse 2000 GB virtio logging disk, so the appliance boots in Panorama mode
  * the factory mgmt address is static 192.168.1.1 (no DHCP), so the mgmt IP,
    hostname and DNS are set over the serial console
  * the mgmt SSH server is switched to an ECDSA host key (10.2 offers only ssh-rsa)
  * optional env PANORAMA_SERIAL: `set serial-number <value>` at boot
  * optional env PANORAMA_DNS: "primary[,secondary]"
"""

import datetime
import glob
import ipaddress
import logging
import os
import re
import select
import signal
import sys
import time
import uuid

import vrnetlab

STARTUP_CONFIG_FILE = "/config/startup-config.cfg"
LOG_DISK = "/panorama-logdisk.qcow2"
# Panorama on KVM only supports 2 TB logging disks (docs: enter 2000 GB)
LOG_DISK_SIZE = "2000G"
FACTORY_PASSWORD = "admin"
SSH_PROFILE = "vrnetlab"

PROMPT = re.compile(r"[\w.\-]+@[\w.\-]+[>#] ?$")

# what bootstrap_spin() looks for on the console, in order of precedence
BOOT_PATTERNS = [
    re.compile(r"Login incorrect"),
    re.compile(r"CMS login:"),
    # "<hostname> login: " on a line of its own, not the "...last successful login: 0" banner
    re.compile(r"(?m)^(?!\S*CMS)\S+ login: *$"),
    re.compile(r"Password:"),
    re.compile(r"Enter old password :"),
    re.compile(r"Enter new password :"),
    re.compile(r"Confirm password\s*:"),
    re.compile(r"admin@\S+>"),
]
# console output kept for matching between two matches (bytes)
CONSOLE_KEEP = 4096
# seconds without console output before a carriage return is sent to get a fresh prompt
QUIET_NUDGE = 30


def handle_SIGCHLD(signal, frame):
    os.waitpid(-1, os.WNOHANG)


def handle_SIGTERM(signal, frame):
    sys.exit(0)


signal.signal(signal.SIGINT, handle_SIGTERM)
signal.signal(signal.SIGTERM, handle_SIGTERM)
signal.signal(signal.SIGCHLD, handle_SIGCHLD)

TRACE_LEVEL_NUM = 9
logging.addLevelName(TRACE_LEVEL_NUM, "TRACE")


def trace(self, message, *args, **kws):
    # Yes, logger takes its '*args' as 'args'.
    if self.isEnabledFor(TRACE_LEVEL_NUM):
        self._log(TRACE_LEVEL_NUM, message, args, **kws)


logging.Logger.trace = trace


class Panorama_vm(vrnetlab.VM):
    def __init__(self, hostname, username, password, conn_mode):
        disk_image = ""
        for e in sorted(glob.glob("/panorama-*.qcow2")):
            if "overlay" not in e and e != LOG_DISK:
                disk_image = e
        if disk_image == "":
            logging.getLogger().info("Disk image was not found")
            exit(1)
        super(Panorama_vm, self).__init__(
            username,
            password,
            disk_image=disk_image,
            ram=32768,
            cpu="host",
            smp="16",
            driveif="virtio",
        )
        # PAN-OS host names: up to 31 characters, letters, digits, '-', '_', '.'
        self.hostname = re.sub(r"[^A-Za-z0-9._-]", "-", hostname)[:31]
        self.conn_mode = conn_mode
        # mgmt + ethernet1/1 .. ethernet1/5
        self.num_nics = 5
        self.nic_type = "virtio-net-pci"
        # UUID env if set, else one derived from the node name: unique per node and stable
        # across container restarts (it is part of what Panorama reports for licensing)
        self.uuid = os.getenv("UUID") or str(
            uuid.uuid5(uuid.NAMESPACE_DNS, f"{self.hostname}.panorama.vrnetlab")
        )
        # ports the firewalls / collectors open towards Panorama (host-forwarded mgmt only)
        #   443 web UI + API, 3978 device management, 28443 software/content from Panorama
        self.mgmt_tcp_ports = [80, 443, 3978, 28443]

        # logging disk: with it (and 16 vCPU / 32 GB) the appliance boots in Panorama mode
        if not os.path.exists(LOG_DISK):
            self.logger.info(f"Creating {LOG_DISK_SIZE} sparse logging disk {LOG_DISK}")
            vrnetlab.run_command(["qemu-img", "create", "-f", "qcow2", LOG_DISK, LOG_DISK_SIZE])
        self.qemu_args.extend(["-drive", f"if=virtio,file={LOG_DISK}"])

        self.login_password = FACTORY_PASSWORD
        self.console = b""
        self.quiet = 0

    # Sizing. containerlab's paloalto_panos kind always injects the PA-VM defaults
    # (QEMU_SMP=2, QEMU_MEMORY=6144, QEMU_CPU=qemu64). With those Panorama falls back to
    # management-only mode and disables the logging disk (seen with 4 vCPU / 16 GB), so
    # the QEMU_* variables are ignored here and PANORAMA_* are used instead.
    @property
    def ram(self):
        return vrnetlab.get_digits(os.environ.get("PANORAMA_MEMORY", "32768"))

    @property
    def smp(self):
        return os.environ.get("PANORAMA_SMP", "16")

    @property
    def cpu(self):
        return os.environ.get("PANORAMA_CPU", "host")

    def run(self, cmd, timeout=60, prompt=PROMPT):
        """Send one line and collect the output up to the next prompt."""
        self.logger.debug(f"writing to serial console: '{cmd}'")
        self.tn.write(f"{cmd}\r".encode())
        return self.read_prompt(timeout, prompt)

    def poll(self, wait=0.2):
        """Console output that is available within `wait` seconds, else b"".

        The scrapli telnet read() blocks until data shows up, so look at the socket first.
        """
        sock = self.scrapli_tn.transport.socket.sock
        readable, _, _ = select.select([sock], [], [], wait)
        return self.tn.read_very_eager() if readable else b""

    def read_prompt(self, timeout=60, prompt=PROMPT):
        buf = ""
        t_end = time.time() + timeout
        while time.time() < t_end:
            data = self.poll()
            if data:
                buf += data.decode(errors="ignore").replace("\r", "")
                continue
            if prompt.search(buf):
                # make sure the device is really done talking
                data = self.poll(0.5)
                if not data:
                    return buf
                buf += data.decode(errors="ignore").replace("\r", "")
        self.logger.warning(f"no prompt within {timeout}s, got: {buf[-300:]!r}")
        return buf

    def bootstrap_spin(self):
        """This function should be called periodically to do work."""

        if self.spins > 600:
            # too many spins with no result ->  give up
            self.logger.info("To many spins with no result, restarting")
            self.console = b""
            self.quiet = 0
            self.stop()
            self.start()
            return

        # Read without blocking and match against everything seen since the last match:
        # a prompt can arrive split over two reads, and the console has been seen to stop
        # in the middle of the first CLI prompt until it gets some input.
        data = self.poll(1)
        if not data:
            self.spins += 1
            self.quiet += 1
            if self.quiet >= QUIET_NUDGE:
                self.logger.debug(f"console quiet for {QUIET_NUDGE}s, sending a carriage return")
                self.quiet = 0
                self.tn.write(b"\r")
            return

        self.logger.trace("OUTPUT: %s" % data.decode(errors="ignore"))
        self.console = (self.console + data)[-CONSOLE_KEEP:]
        self.spins = 0
        self.quiet = 0

        text = self.console.decode(errors="ignore")
        ridx = next((i for i, pat in enumerate(BOOT_PATTERNS) if pat.search(text)), None)
        if ridx is not None:  # got a match!
            self.console = b""
            if ridx == 0:
                # first boot uses the factory password, a restarted node the configured one
                self.login_password = (
                    self.password if self.login_password == FACTORY_PASSWORD else FACTORY_PASSWORD
                )
                self.logger.debug("login incorrect, trying the other password in a bit")
                # a fresh login prompt follows "Login incorrect" (and is part of this match's
                # buffer), so answer it directly
                time.sleep(10)
                self.wait_write("admin", wait=None)
            elif ridx == 1:
                # "CMS login:" / "PA-CMS login:" = management plane still starting
                self.logger.debug("Panorama is still booting (CMS login prompt)")
                time.sleep(20)
                self.tn.write(b"\r")
            elif ridx == 2:
                self.logger.debug("sending username 'admin'")
                self.wait_write("admin", wait=None)
            elif ridx == 3:
                self.logger.debug("sending password")
                self.wait_write(self.login_password, wait=None)
            elif ridx == 4:
                self.logger.debug("sending 'old' password")
                self.wait_write(FACTORY_PASSWORD, wait=None)
            elif ridx == 5:
                self.logger.debug("sending 'new' password")
                self.wait_write(self.password, wait=None)
            elif ridx == 6:
                self.logger.debug("confirming 'new' password")
                self.wait_write(self.password, wait=None)
            elif ridx == 7:
                # run main config!
                self.bootstrap_config()
                self.startup_config()
                self.set_serial_number()
                self.show_summary()
                # close telnet connection
                self.tn.close()
                # startup time?
                startup_time = datetime.datetime.now() - self.start_time
                self.logger.info("Startup complete in: %s" % startup_time)
                # mark as running
                self.running = True
                return

        return

    def mgmt_settings(self):
        """Returns (ip, netmask, gateway, [dns]) for the Panorama MGT interface."""
        iface = ipaddress.ip_interface(self.mgmt_address_ipv4)
        gateway = self.mgmt_gw_ipv4
        dns = [d.strip() for d in os.environ.get("PANORAMA_DNS", "").split(",") if d.strip()]
        if not dns and not self.mgmt_passthrough:
            # the qemu user-mode network has its own DNS forwarder
            dns = [str(ipaddress.ip_network(self.mgmt_subnet)[self.mgmt_host_ip + 1])]
        return str(iface.ip), str(iface.netmask), gateway, dns[:2]

    def commit(self):
        out = self.run("commit", timeout=900)
        if "Configuration committed successfully" in out:
            self.logger.info("commit succeeded")
            return True
        self.logger.error(f"commit did not report success: {out[-500:]!r}")
        return False

    def bootstrap_config(self):
        """Do the actual bootstrap config"""
        self.logger.info("applying bootstrap configuration")
        # drop whatever is left of the login banner
        while self.poll(1):
            pass

        # disable paging/fancy terminal stuff
        self.run("set cli scripting-mode on", timeout=15)
        self.run("set cli pager off", timeout=15)

        # the auto commit that runs at every boot has to finish first
        for _ in range(90):
            out = self.run("show jobs processed", timeout=30)
            if re.search(r"AutoCom\s+FIN", out):
                self.logger.debug("auto commit complete, begin configuration")
                break
            self.logger.debug("auto commit not finished yet, sleeping...")
            time.sleep(10)
        else:
            self.logger.warning("auto commit did not finish in time, configuring anyway")

        ip, netmask, gateway, dns = self.mgmt_settings()
        self.logger.info(f"mgmt: {ip} {netmask} gw {gateway} dns {dns} hostname {self.hostname}")

        self.run("configure")
        self.run("set deviceconfig system type static")
        self.run(
            f"set deviceconfig system ip-address {ip} netmask {netmask} default-gateway {gateway}"
        )
        self.run(f"set deviceconfig system hostname {self.hostname}")
        if dns:
            servers = f"primary {dns[0]}" + (f" secondary {dns[1]}" if len(dns) > 1 else "")
            self.run(f"set deviceconfig system dns-setting servers {servers}")

        # configure mgmt user
        self.run(
            f"set mgt-config users {self.username} password",
            prompt=re.compile(r"Enter password\s*: ?$"),
        )
        self.run(self.password, prompt=re.compile(r"Confirm password\s*: ?$"))
        self.run(self.password)
        self.run(f"set mgt-config users {self.username} permissions role-based superuser yes")

        # PAN-OS 10.2 only offers an ssh-rsa host key by default, which current OpenSSH
        # clients refuse ("no matching host key type found"). Offer an ECDSA key instead.
        self.run(
            f"set deviceconfig system ssh profiles mgmt-profiles server-profiles {SSH_PROFILE} "
            "default-hostkey key-type ECDSA 256"
        )
        self.run(f"set deviceconfig system ssh mgmt server-profile {SSH_PROFILE}")

        self.logger.debug("committing changes...")
        self.commit()
        self.run("exit")

        # the new host key type is only used after a (confirmed) restart of the mgmt sshd
        self.run("set ssh service-restart mgmt", timeout=30, prompt=re.compile(r"\(y or n\)\s*$"))
        out = self.run("y", timeout=120)
        if "Successfully restarted SSH" in out:
            self.logger.info("mgmt SSH restarted with the ECDSA host key")
        else:
            self.logger.error(f"mgmt SSH restart did not report success: {out[-300:]!r}")

    def startup_config(self):
        """Load additional config (set commands, one per line) provided by user."""

        if not os.path.exists(STARTUP_CONFIG_FILE):
            self.logger.trace(f"Startup config file {STARTUP_CONFIG_FILE} is not found")
            return

        with open(STARTUP_CONFIG_FILE) as file:
            config_lines = [line.rstrip() for line in file.readlines()]
        config_lines = [l for l in config_lines if l.strip() and not l.lstrip().startswith("#")]

        self.logger.info(f"Writing {len(config_lines)} lines from {STARTUP_CONFIG_FILE}")

        self.run("configure")
        for line in config_lines:
            out = self.run(line)
            if re.search(r"Invalid syntax|Unknown command|Server error", out):
                self.logger.error(f"startup-config line rejected: {line!r}: {out[-300:]!r}")

        self.logger.debug("committing user config...")
        self.commit()
        self.run("exit")

    def set_serial_number(self):
        """PANORAMA_SERIAL: register the appliance serial number (operational command)."""
        serial = os.environ.get("PANORAMA_SERIAL", "").strip()
        if not serial:
            return
        if not re.fullmatch(r"[A-Za-z0-9]+", serial):
            self.logger.error("PANORAMA_SERIAL has unexpected characters, not applying it")
            return
        out = self.run(f"set serial-number {serial}", timeout=120)
        answer = " ".join(out.split("\n", 1)[-1].split())
        if re.search(r"not a valid|Invalid syntax|[Ee]rror|[Ff]ail", out):
            self.logger.error(f"PANORAMA_SERIAL was rejected: {answer!r}")
        else:
            self.logger.info(f"PANORAMA_SERIAL applied: {answer!r}")

    def show_summary(self):
        out = self.run("show system info", timeout=30)
        keep = ("hostname", "ip-address", "serial", "sw-version", "system-mode", "num-cpus", "ram-in-gb")
        for line in out.split("\n"):
            if line.split(":")[0] in keep:
                self.logger.info(f"panorama {line.strip()}")
        if "system-mode: panorama" not in out:
            self.logger.error(
                "NOT in Panorama mode (logging disk unused): give the node more "
                "PANORAMA_SMP / PANORAMA_MEMORY (16 / 32768 are known to work)"
            )
        self.run("exit", timeout=5, prompt=re.compile(r"login: ?$"))


class Panorama(vrnetlab.VR):
    def __init__(self, hostname, username, password, conn_mode):
        super(Panorama, self).__init__(username, password)
        self.vms = [Panorama_vm(hostname, username, password, conn_mode)]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="")
    parser.add_argument("--trace", action="store_true", help="enable trace level logging")
    parser.add_argument("--hostname", default="panorama", help="Panorama hostname")
    parser.add_argument("--username", default="admin", help="Username")
    parser.add_argument("--password", default="Admin@123", help="Password")
    parser.add_argument(
        "--connection-mode",
        default="tc",
        help="Connection mode to use in the datapath",
    )
    args = parser.parse_args()

    LOG_FORMAT = "%(asctime)s: %(module)-10s %(levelname)-8s %(message)s"
    logging.basicConfig(format=LOG_FORMAT)
    logger = logging.getLogger()

    logger.setLevel(logging.DEBUG)
    if args.trace:
        logger.setLevel(1)

    vrnetlab.boot_delay()

    vr = Panorama(args.hostname, args.username, args.password, args.connection_mode)
    vr.start()
