# Cisco IOL (IOS on Linux)

This is the Containerlab/vrnetlab image for Cisco IOL (IOS on Linux). The binary images are distributed as part of Cisco Modeling Labs (CML).

Compared to other Cisco images, IOL runs very lightly: it executes purely as a binary and does not need a virtualisation layer.

There are two types of IOL:

- **IOL:** Intended for Layer 3 operation as a router.
- **IOL-L2:** Intended to operate as a Layer 2/L2+ switch.

## Prerequisites

- Docker
- GNU Make
- Python 3
- A Cisco CML installation with access to the IOL refplat images
- Appropriate Cisco licensing and the required `.iourc` file

## Building the images

### CML 2.10 and newer

From CML 2.10, IOL is distributed as a container image archive. The build automatically extracts the IOL executable and `.iourc` file from the archive using `extract_cml_iol.py`.

Copy the downloaded archives into this directory. Keep their original filenames.

| Image type    | Archive filename           | Generated image tag |
| ------------- | -------------------------- | ------------------- |
| IOL router    | `iol-xe-17-18-02.tar.gz`   | `17.18.02`          |
| IOL-L2 switch | `ioll2-xe-17-18-02.tar.gz` | `L2-17.18.02`       |

Build the router image:

```sh
make IMAGE=iol-xe-17-18-02.tar.gz docker-build
```

Build the Layer 2 switch image:

```sh
make IMAGE=ioll2-xe-17-18-02.tar.gz docker-build
```

By default, images are tagged under `vrnetlab/cisco_iol`.

To use a different local image repository or registry prefix:

```sh
make IMAGE=iol-xe-17-18-02.tar.gz REGISTRY=local-test/ docker-build
make IMAGE=ioll2-xe-17-18-02.tar.gz REGISTRY=local-test/ docker-build
```

This produces:

```text
local-test/cisco_iol:17.18.02
local-test/cisco_iol:L2-17.18.02
```

### CML 2.9 and older

Older CML refplats distribute loose IOL binaries rather than container image archives.

Copy the executable into this directory and rename it using the expected filename:

| Image type    | Binary filename                          | Expected filename           | Generated image tag |
| ------------- | ---------------------------------------- | --------------------------- | ------------------- |
| IOL router    | `x86_64_crb_linux-adventerprisek9-ms`    | `cisco_iol-17.12.01.bin`    | `17.12.01`          |
| IOL-L2 switch | `x86_64_crb_linux_l2-adventerprisek9-ms` | `cisco_iol-L2-17.12.01.bin` | `L2-17.12.01`       |

Build using the same Make target:

```sh
make IMAGE=cisco_iol-17.12.01.bin docker-build
make IMAGE=cisco_iol-L2-17.12.01.bin docker-build
```

### Verify the generated images

Check the resulting images:

```sh
docker images | grep cisco_iol
```

Example:

```text
REPOSITORY             TAG           IMAGE ID       SIZE
vrnetlab/cisco_iol     17.12.01      <image-id>     <size>
vrnetlab/cisco_iol     L2-17.12.01   <image-id>     <size>
```

## Using the images with Containerlab

Define the images in your Containerlab topology.

For an IOL router:

```yaml
topology:
  nodes:
    r1:
      kind: cisco_iol
      image: vrnetlab/cisco_iol:17.18.02
```

For an IOL-L2 switch, set `type: l2`:

```yaml
topology:
  nodes:
    sw1:
      kind: cisco_iol
      type: l2
      image: vrnetlab/cisco_iol:L2-17.18.02
```

### Automating startup configuration

Containerlab supports startup configuration files for Cisco IOL nodes.

For example, organize the lab as follows:

```text
mylab/
├── topology.clab.yml
└── configs/
    ├── r1.cfg
    └── sw1.cfg
```

Reference the configuration files in the topology:

```yaml
name: cisco-iol-basic

topology:
  nodes:
    r1:
      kind: cisco_iol
      image: vrnetlab/cisco_iol:17.18.02
      startup-config: configs/r1.cfg

    sw1:
      kind: cisco_iol
      type: l2
      image: vrnetlab/cisco_iol:L2-17.18.02
      startup-config: configs/sw1.cfg
```

Example router configuration (`configs/r1.cfg`):

```text
hostname R1

interface Ethernet0/1
 description TO-SW1
 ip address 192.168.10.1 255.255.255.0
 no shutdown

interface Ethernet0/2
 description TO-PC3
 ip address 192.168.20.1 255.255.255.0
 no shutdown
```

Example switch configuration (`configs/sw1.cfg`):

```text
hostname SW1

interface Ethernet0/1
 description TO-PC1
 switchport mode access
 no shutdown
```
