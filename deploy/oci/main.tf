terraform {
  required_version = ">= 1.5.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 7.0"
    }
  }
}

variable "compartment_ocid" {
  description = "Compartment in the tenancy's home region"
  type        = string
}

variable "availability_domain" {
  description = "Optional OCI availability domain override"
  type        = string
  default     = ""
}

variable "ssh_public_key" {
  description = "One OpenSSH public key for the Ubuntu user"
  type        = string
  validation {
    condition     = can(regex("^ssh-ed25519 [A-Za-z0-9+/=]+([ ][^\\r\\n]+)?$", trimspace(var.ssh_public_key)))
    error_message = "Provide an OpenSSH Ed25519 public key."
  }
}

variable "ssh_source_cidr" {
  description = "IPv4 range allowed to administer this instance over SSH"
  type        = string
  default     = "0.0.0.0/0"
  validation {
    condition     = can(cidrnetmask(var.ssh_source_cidr))
    error_message = "Provide a valid IPv4 CIDR."
  }
}

data "oci_identity_availability_domains" "region" {
  compartment_id = var.compartment_ocid
}

data "oci_core_images" "ubuntu" {
  compartment_id           = var.compartment_ocid
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "24.04"
  shape                    = "VM.Standard.A1.Flex"
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
  filter {
    name   = "display_name"
    values = ["^Canonical-Ubuntu-24\\.04-aarch64-.*"]
    regex  = true
  }
}

locals {
  availability_domain = coalesce(var.availability_domain, data.oci_identity_availability_domains.region.availability_domains[0].name)
}

resource "oci_core_vcn" "studio" {
  compartment_id = var.compartment_ocid
  display_name   = "creator-pilot"
  cidr_blocks    = ["10.80.0.0/16"]
}

resource "oci_core_internet_gateway" "studio" {
  compartment_id = var.compartment_ocid
  display_name   = "creator-pilot"
  vcn_id         = oci_core_vcn.studio.id
  enabled        = true
}

resource "oci_core_route_table" "studio" {
  compartment_id = var.compartment_ocid
  display_name   = "creator-pilot"
  vcn_id         = oci_core_vcn.studio.id
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.studio.id
  }
}

resource "oci_core_security_list" "studio" {
  compartment_id = var.compartment_ocid
  display_name   = "creator-pilot"
  vcn_id         = oci_core_vcn.studio.id

  dynamic "ingress_security_rules" {
    for_each = {
      22  = var.ssh_source_cidr
      80  = "0.0.0.0/0"
      443 = "0.0.0.0/0"
    }
    content {
      source   = ingress_security_rules.value
      protocol = "6"
      tcp_options {
        min = tonumber(ingress_security_rules.key)
        max = tonumber(ingress_security_rules.key)
      }
    }
  }

  egress_security_rules {
    destination = "0.0.0.0/0"
    protocol    = "all"
  }
}

resource "oci_core_subnet" "studio" {
  compartment_id             = var.compartment_ocid
  display_name               = "creator-pilot"
  vcn_id                     = oci_core_vcn.studio.id
  cidr_block                 = "10.80.1.0/24"
  route_table_id             = oci_core_route_table.studio.id
  security_list_ids          = [oci_core_security_list.studio.id]
  prohibit_public_ip_on_vnic = false
}

resource "oci_core_instance" "studio" {
  compartment_id      = var.compartment_ocid
  availability_domain = local.availability_domain
  display_name        = "creator-pilot"
  shape               = "VM.Standard.A1.Flex"

  shape_config {
    ocpus         = 2
    memory_in_gbs = 8
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.studio.id
    assign_public_ip = true
  }

  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = 50
    boot_volume_vpus_per_gb = 10
  }

  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  metadata = {
    ssh_authorized_keys = trimspace(var.ssh_public_key)
  }
}

output "public_ipv4" {
  description = "Public address for authorized SSH and HTTPS setup"
  value       = oci_core_instance.studio.public_ip
}

output "ssh_username" {
  description = "Default Canonical Ubuntu administrator"
  value       = "ubuntu"
}
