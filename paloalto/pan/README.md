# pan / PA-VM

This is the vrnetlab docker image for Palo Alto PA-VM firewalls.

## Building the docker image

Download PA-VM in KVM/qcow2 format from the Palo Alto website (you will need a login/access).
Place the .qcow2 file in this directory and run `make`. The resulting image is called
`vrnetlab/paloalto_pa-vm:VERSION`. You can tag it with something else if you want, like
`my-repo.example.com/paloalto_pa-vm`, and then push it to your repo.

It's been tested to boot, respond to SSH and have correct interface mapping
with the following images:

* PA-VNM-KVM-7.0.1.qcow2
* PA-VNM-KVM-9.1.9.qcow2
* PA-VNM-KVM-10.0.6.qcow2
* PA-VM-KVM-10.2.10.qcow2
* PA-VM-KVM-11.2.3-h3.qcow2
* PA-VM-KVM-11.2.5.qcow2

## Advanced Routing

The firewall boots with the legacy routing engine (virtual routers) by default. Set the
`ADVANCED_ROUTING` environment variable to `true` to boot the same image with the Advanced Routing
Engine (logical routers). This requires PAN-OS 11.0 or later (tested with 11.2.5); older releases ignore
the setting and boot with the legacy engine:

```yaml
topology:
  nodes:
    fw1:
      kind: paloalto_panos
      image: vrnetlab/paloalto_pa-vm:11.2.5
      env:
        ADVANCED_ROUTING: "true"
```

The startup config then has to use `set network logical-router ...` instead of
`set network virtual-router ...`. Use `show system info | match advanced-routing` to check the mode.

## System requirements

* CPU: 2 core
* RAM: 6GB
* Disk: 6-8GB for the docker image
