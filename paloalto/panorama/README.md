# vrnetlab / Palo Alto Panorama

This is the vrnetlab docker image for the Palo Alto Networks Panorama virtual
appliance (the KVM image).

## Building the docker image

Download the Panorama KVM base image (qcow2) from the Palo Alto Networks
support portal (a login is required), copy it to this directory as
`panorama-<version>.qcow2` and run `make`:

```
cp /path/to/panorama-kvm-image.qcow2 panorama-10.2.3.qcow2
make
```

The result is `vrnetlab/paloalto_panorama:<version>`, with the version taken
from the file name (`panorama-10.2.3.qcow2` -> `10.2.3`). Only the system disk
is needed; the logging disk is created when a node starts.

Tested with:

* Panorama 10.2.3 (81 GB system disk)

## System requirements

* CPU: 16 cores
* RAM: 32 GB
* Disk: about 5 GB for the image. Every node adds a sparse 2000 GB logging
  disk that only takes the space Panorama actually writes to it.

Panorama picks its system mode at boot from the resources it finds. With
16 vCPUs, 32 GB of RAM and the logging disk it comes up in Panorama mode. With
4 vCPUs and 16 GB the same image came up in `management-only` mode with the
logging disk disabled; values in between were not tried. The launcher logs the
resulting mode at the end of the boot.

## Usage

With containerlab the image works with the `paloalto_panos` kind:

```yaml
name: panorama
topology:
  nodes:
    pano1:
      kind: paloalto_panos
      image: vrnetlab/paloalto_panorama:10.2.3
```

The first boot takes 4 to 10 minutes. The launcher then:

* logs in on the serial console and replaces the factory password
  (`admin` / `admin`) with the one passed in `--password`,
* sets the management address, gateway, DNS and host name (the factory
  management address is a static 192.168.1.1, Panorama does not use DHCP),
* gives the `--username` account the superuser role,
* switches the management SSH server to an ECDSA host key (see below),
* applies `/config/startup-config.cfg`, if present: one configuration mode
  `set` command per line, committed at the end.

The serial console is available on TCP port 5000 of the container.

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PANORAMA_SMP` | `16` | number of vCPUs |
| `PANORAMA_MEMORY` | `32768` | RAM in MB |
| `PANORAMA_CPU` | `host` | qemu CPU model |
| `PANORAMA_SERIAL` | unset | serial number to register with `set serial-number` |
| `PANORAMA_DNS` | see below | DNS servers, `primary[,secondary]` |
| `UUID` | derived from the host name | VM UUID |

`QEMU_SMP`, `QEMU_MEMORY` and `QEMU_CPU` are ignored on purpose: the
containerlab `paloalto_panos` kind always sets them to the PA-VM values
(2 vCPUs, 6 GB, `qemu64`), which are too small for Panorama.

`PANORAMA_SERIAL` only runs `set serial-number`. Panorama stores whatever
value it is given without checking it locally, so retrieving the licenses
(`request license fetch`, which needs Internet access from the management
interface) is left to the user.

### Management interface

By default the management interface is host-forwarded: the VM uses 10.0.0.15
behind qemu user-mode networking, its DNS server is the qemu forwarder
(10.0.0.3) and these ports are forwarded from the container address: TCP 22,
80, 443, 3978 (device management) and 28443 (software and content for managed
devices), UDP 161.

Set `CLAB_MGMT_PASSTHROUGH: "true"` when firewalls, log collectors or an HA
peer have to reach Panorama on its own address. The VM then uses the
container's IPv4 address and gateway directly. No DNS server is configured in
this mode unless `PANORAMA_DNS` is set. IPv6 is not configured.

### Interfaces

* `eth0` - management (MGT)
* `eth1` to `eth5` - `ethernet1/1` to `ethernet1/5`

Panorama configures `ethernet1/1` to `ethernet1/5` in the entry of its local
Log Collector, which is named after the appliance serial number:

```
set log-collector <serial> deviceconfig system eth1 ip-address 192.0.2.1 netmask 255.255.255.0
set log-collector <serial> deviceconfig system eth1 service disable-icmp no
set log-collector <serial> disk-settings disk-pair A
set log-collector-group default logfwd-setting collectors <serial>
```

With only the two `eth1` lines committed the interfaces stayed down; they came
up after a commit that also had the disk pair and the Collector Group.

### SSH host key

PAN-OS 10.2 only offers an `ssh-rsa` host key by default, which OpenSSH 8.8
and later refuse (`no matching host key type found. Their offer: ssh-rsa`).
The launcher therefore creates an SSH server profile named `vrnetlab` with
`default-hostkey key-type ECDSA 256`, assigns it to the management interface
and restarts the management SSH service.

## Known limitations

* The node is unlicensed unless a serial number is supplied. Managing devices
  needs a licensed Panorama, and the local Log Collector entry (and with it
  `ethernet1/1` to `ethernet1/5`) needs the serial number.
* Nothing is persisted outside the container: the system disk overlay and the
  logging disk are lost when the container is removed. A container restart
  keeps them.
