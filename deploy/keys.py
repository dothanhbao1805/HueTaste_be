"""Provision separate, command-restricted SSH credentials for the two GitHub repositories."""
from pathlib import Path
import subprocess
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as fmt


def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def main():
    folder = Path(".ci-bootstrap")
    folder.mkdir(exist_ok=True)
    host = next(line.split()[1] for line in output("ssh", "-G", "huetaste").splitlines()
                if line.startswith("hostname "))
    hosts = "\n".join(line for line in output("ssh-keygen", "-F", host).splitlines()
                      if line and not line.startswith("#"))
    if not hosts:
        raise SystemExit("Verify SSH host in known_hosts before setup.")
    for service, suffix in (("api", "be"), ("web", "fe")):
        repo = "dothanhbao1805/HueTaste_" + suffix
        pub = folder / (service + ".pub")
        if pub.exists():
            print("Already provisioned:", repo)
            continue
        key = Ed25519PrivateKey.generate()
        for name, value in {
            "VPS_HOST": host.encode(),
            "VPS_KNOWN_HOSTS": hosts.encode(),
            "VPS_SSH_KEY": key.private_bytes(fmt.Encoding.PEM, fmt.PrivateFormat.OpenSSH, fmt.NoEncryption()),
        }.items():
            subprocess.run(["gh", "secret", "set", name, "-R", repo], input=value, check=True, timeout=120)
        pub.write_bytes(key.public_key().public_bytes(fmt.Encoding.OpenSSH, fmt.PublicFormat.OpenSSH) + b"\n")
        print("Provisioned:", repo)


if __name__ == "__main__":
    main()
