#!/usr/bin/env bash
set -euo pipefail
cd /srv/huetaste/app/be
umask 077
test "$(id -u)" = 0
test -s ../be/compose.production.yml
for service in api web; do
    key="/srv/huetaste/shared/$service.pub"
    ssh-keygen -l -f "$key"
    [[ $(wc -l < "$key") == 1 ]]
    grep -Exq 'ssh-ed25519 [A-Za-z0-9+/=]+' "$key"
done
install -d -m 700 /srv/huetaste/{releases,logs,backups/mysql,backups/uploads}
install -m 755 deploy/release.py /usr/local/sbin/huetaste-release
touch ../../shared/versions.env
chmod 600 ../../shared/versions.env
/usr/local/sbin/huetaste-release init
/usr/local/sbin/huetaste-release backup

if ! id huetaste-ci >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/huetaste-ci --shell /bin/sh huetaste-ci
fi
test "$(getent passwd huetaste-ci | cut -d: -f6)" = /var/lib/huetaste-ci
install -d -o root -g root -m 755 /var/lib/huetaste-ci{,/.ssh}
tmp=$(mktemp -d)
trap 'rm -f "$tmp/keys" "$tmp/sudo"; rmdir "$tmp"' EXIT
for service in api web; do
    echo "huetaste-ci ALL=(root) NOPASSWD: /usr/local/sbin/huetaste-release $service" >> "$tmp/sudo"
    printf 'restrict,command="sudo -n /usr/local/sbin/huetaste-release %s" %s\n' "$service" "$(cat ../../shared/$service.pub)" >> "$tmp/keys"
done
visudo -cf "$tmp/sudo"
install -m 440 "$tmp/sudo" /etc/sudoers.d/huetaste-ci
install -m 644 "$tmp/keys" /var/lib/huetaste-ci/.ssh/authorized_keys
echo '0 2 * * * root /usr/local/sbin/huetaste-release backup >> /srv/huetaste/logs/backup.log 2>&1' > /etc/cron.d/huetaste
chmod 644 /etc/cron.d/huetaste
systemctl is-active cron
echo 'HueTaste release service ready'
