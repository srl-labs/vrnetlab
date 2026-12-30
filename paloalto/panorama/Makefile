VENDOR=PaloAlto
NAME=Panorama
IMAGE_FORMAT=qcow2
IMAGE_GLOB=panorama-*.qcow2

# name the Panorama KVM system disk panorama-<version>.qcow2, for example:
# panorama-10.2.3.qcow2 -> vrnetlab/paloalto_panorama:10.2.3
VERSION=$(shell echo $(IMAGE) | sed -re "s/panorama-(.*)\.qcow2/\1/")

-include ../../makefile-sanity.include
-include ../../makefile.include
