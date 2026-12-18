#!/bin/bash
# Runs once, on the server's first boot. It installs the tools only. Each deploy
# (deploy/install.sh) sets up the app, nginx, HTTPS and backups from the repository.
set -euxo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  docker.io docker-compose-v2 nginx certbot jq curl unzip ca-certificates unattended-upgrades

# AWS CLI v2, AWS's own build, into /usr/local/bin (on the PATH for SSM and systemd).
curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscliv2.zip
unzip -q /tmp/awscliv2.zip -d /tmp
/tmp/aws/install --update
rm -rf /tmp/aws /tmp/awscliv2.zip

# Container logs rotate, so they can't fill the disk.
cat > /etc/docker/daemon.json <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "5" } }
JSON
systemctl restart docker
systemctl enable docker nginx

# 1 GB of swap: room for a memory spike instead of the kernel killing PostgreSQL.
if [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Security updates install themselves (Ubuntu's default, made explicit).
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'APT'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT
mkdir -p /opt/ohq/releases /var/www/certbot /var/backups/ohq
