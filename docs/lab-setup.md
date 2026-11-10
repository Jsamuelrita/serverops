# Linux Lab Setup

This documents the virtual machine that ServerOps monitors.

## Host
- Windows 11, VirtualBox 7.2.22 (base package only, no Extension Pack)

## Virtual machine
- Name: serverops-lab
- OS: Ubuntu Server 26.04.1 LTS (amd64), installed manually
- Memory: 2048 MB
- CPUs: 2
- Disk: 25 GB, dynamically allocated
- Firmware: BIOS (EFI disabled)
- Network: Bridged Adapter, so the VM has its own address on the home network
- Hostname: serverops-lab
- Remote access: OpenSSH server, used from Windows PowerShell
- Python: 3.14.4 (from the Ubuntu packages)

## Notes
- The VM address comes from DHCP and may change. Check it inside the VM with `ip -4 addr show enp0s3`.
- Virtual disks, ISO files, passwords, and keys are never committed to this repository.