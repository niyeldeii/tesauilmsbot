# Deploying to Oracle Cloud (Always Free)

The bot uses long polling, so it needs an always-on process and **no inbound
ports at all**. A 1 GB Always Free instance is more than enough — the PDFs are
downloaded by students straight from the links in `file_index.json` and never
pass through this server.

## 1. Sign up — pick the region carefully

At <https://cloud.oracle.com/free>, choose **Amsterdam** or **Frankfurt** as
your home region.

> Your home region **cannot be changed after signup**, and Always Free
> resources only exist in your home region. Telegram's Bot API is hosted in
> Amsterdam (Equinix AM4/AM5), so picking one of these keeps the bot ~2–10 ms
> from Telegram instead of ~150 ms.

A card is required for identity verification. Always Free resources are not
charged, and the account stays on the free tier until you explicitly upgrade.

## 2. Create the instance

**Compute → Instances → Create instance**

- **Image:** Oracle Linux 9 (the OCI default) or Ubuntu 24.04 — both work; the
  commands below cover each
- **Shape:** `VM.Standard.A1.Flex` (ARM), 1 OCPU / 6 GB — well inside the free
  4 OCPU / 24 GB allowance. `VM.Standard.E2.1.Micro` (1 GB) is also Always
  Free and plenty for this bot
- **Networking:** **Create new virtual cloud network** and **Create new public
  subnet**. On a fresh tenancy there is no VCN to select, and the instance
  cannot launch without a subnet. Creating the VCN here also creates the
  internet gateway and route rules.
- **Public IPv4:** automatically assign. Leave private IPv4 on automatic and
  skip IPv6.

The public IP is only so *you* can reach the box over SSH — the bot dials out
to Telegram and nothing on the internet ever connects to it. A private subnet
behind a NAT gateway would work too and is stricter, but then you need OCI
Bastion for shell access.

### SSH keys

Generate the key locally rather than letting Oracle mint one, so the private
half never leaves your machine:

```bash
ssh-keygen -t ed25519 -C "tesauilmsbot" -f ~/.ssh/tesauilmsbot
cat ~/.ssh/tesauilmsbot.pub
```

Choose **Paste public key** and paste that. If you do use Oracle's generator,
download the private key before leaving the page — it is not shown again, and
there is no password login to fall back on.

Under **Advanced options**:

- **Capacity type: On-demand.** Not Preemptible — that lets Oracle reclaim the
  instance at any moment, which would take the bot offline without warning.
- **Restore instance lifecycle state after infrastructure maintenance:
  enabled**, so the instance comes back *running* after Oracle maintenance
  rather than sitting stopped.
- **Live migration:** leave on the default.
- **Require an authorization header (IMDSv2):** safe to enable. The bot never
  reads instance metadata, and it blocks a class of metadata-theft attacks.
- Dedicated host, capacity reservation, and compute cluster are all paid
  features — leave them alone.

If you get **"Out of host capacity"** — very common for ARM shapes in
Amsterdam and Frankfurt — switch the shape to `VM.Standard.E2.1.Micro` (AMD,
1 OCPU / 1 GB). It's also Always Free, always available, and plenty for this
bot. Retrying A1 at off-peak hours sometimes works, but don't wait on it.

Leave the security list alone. Polling needs outbound only, and the default
already allows that.

### Optional: let cloud-init do the install

Paste [`deploy/cloud-init.yaml`](deploy/cloud-init.yaml) into **Initialization
script → Paste cloud-init script**. It installs everything and enables the
service on first boot, so you only need steps 3, 5 and 6 afterwards. It leaves
the token as a placeholder on purpose — anything baked into the init script is
readable from instance metadata later.

## 3. Connect

The default user depends on the image: `opc` on Oracle Linux, `ubuntu` on
Ubuntu.

```bash
ssh -i ~/.ssh/tesauilmsbot opc@<PUBLIC_IP>
```

If you downloaded a key from Oracle instead, `chmod 600` it first — SSH
refuses to use a key that others can read.

## 4. Install

Oracle Linux 9 ships Python 3.9 as `python3`; install 3.12 rather than relying
on it.

```bash
# --- Oracle Linux 9 ---
sudo dnf install -y git python3.12 python3.12-pip
PY=python3.12

# --- Ubuntu 24.04 ---
# sudo apt update && sudo apt install -y git python3-venv
# PY=python3

sudo git clone -b main https://github.com/niyeldeii/tesauilmsbot.git /opt/tesauilmsbot
sudo useradd --system --shell /usr/sbin/nologin --home-dir /opt/tesauilmsbot botuser
sudo chown -R botuser:botuser /opt/tesauilmsbot

sudo -u botuser $PY -m venv /opt/tesauilmsbot/.venv
sudo -u botuser /opt/tesauilmsbot/.venv/bin/pip install -r /opt/tesauilmsbot/requirements.txt
```

## 5. Store the token

```bash
sudo tee /etc/tesauilmsbot.env >/dev/null <<'EOF'
BOT_TOKEN=123456:ABC-your-token-from-BotFather
EOF
sudo chmod 600 /etc/tesauilmsbot.env
```

No quotes around the value, and no spaces around the `=`. systemd reads this
file as root before dropping to `botuser`, so the bot's own user never needs
permission to read your token.

## 6. Start it

```bash
sudo install -m 644 /opt/tesauilmsbot/deploy/tesauilmsbot.service /etc/systemd/system/
sudo restorecon -v /etc/systemd/system/tesauilmsbot.service   # Oracle Linux only
sudo systemctl daemon-reload
sudo systemctl enable --now tesauilmsbot
systemctl status tesauilmsbot
```

On Oracle Linux, SELinux runs enforcing. A unit file copied out of `/opt`
inherits the wrong label and systemd will refuse to load it — `restorecon`
fixes that. (`restorecon` doesn't exist on Ubuntu; skip it there.)

Watch it come up:

```bash
journalctl -u tesauilmsbot -f
```

You want `Navigator Bot is running...`. Now message your bot on Telegram and
send `/start`. It survives reboots and restarts itself on crashes.

## Day-to-day

**Adding materials** — edit the index and save. No restart needed; the bot
notices the change on the next button press.

```bash
sudo -u botuser nano /opt/tesauilmsbot/file_index.json
```

If you typo the JSON, the bot logs the parse error and keeps serving the last
good version rather than going down. Check with:

```bash
python3 -m json.tool /opt/tesauilmsbot/file_index.json >/dev/null && echo OK
```

**Deploying code changes**

```bash
sudo -u botuser git -C /opt/tesauilmsbot pull
sudo systemctl restart tesauilmsbot
```

## Security

**Shielded instance and confidential computing: leave both off.** They defend
the boot chain and encrypt memory in use — threat models for regulated data on
untrusted hardware, not for a bot serving public links. Confidential computing
isn't supported on `E2.1.Micro` anyway, and enabling shielded instance freezes
the instance's settings, so you could no longer change shape afterwards.

What actually matters here is already in place: no inbound ports, the token in
a root-owned `0600` file that the bot's own user cannot read, and an
unprivileged service under systemd's `ProtectSystem=strict`.

The real gap is unpatched packages. Turn on automatic security updates:

```bash
# --- Oracle Linux 9 ---
sudo dnf install -y dnf-automatic
sudo sed -i 's/^upgrade_type = .*/upgrade_type = security/; s/^apply_updates = .*/apply_updates = yes/' \
  /etc/dnf/automatic.conf
sudo systemctl enable --now dnf-automatic.timer

# --- Ubuntu ---
# sudo apt install -y unattended-upgrades
# sudo dpkg-reconfigure -plow unattended-upgrades
```

Kernel updates still need a reboot to take effect. That's safe to do whenever —
the service is enabled, so the bot comes back on its own.

## Keeping the free instance alive

Oracle reclaims Always Free compute that looks idle for 7+ days. A polling bot
is low-CPU and can trip this. The reliable fix is to upgrade the account to
**Pay As You Go** — idle reclamation stops applying, and Always Free resources
remain free. Watch your usage if you do this, since you can then create paid
resources by accident.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `Conflict: terminated by other getUpdates request` | Two copies polling at once. Only one may run — stop the other, including any local `python bot.py`. |
| `401 Unauthorized` | Bad token in `/etc/tesauilmsbot.env`, or quotes left around the value. |
| `📁 File repository is currently empty` | `file_index.json` is missing, unreadable, or not a JSON object. |
| Service restarting in a loop | `journalctl -u tesauilmsbot -n 50`. After 10 failures in 5 minutes systemd stops trying; clear with `systemctl reset-failed tesauilmsbot`. |
| Buttons do nothing | Menu built before an index change. Send `/start` for a fresh one. |
| `Shape ... is not valid for image ...` at launch | Architecture mismatch — an aarch64 image with an x86 shape, or the reverse. Choose the shape first, then the image; the picker filters by the selected shape. |

The bot itself is architecture-agnostic: every dependency is pure Python, so
ARM (`A1.Flex`) and x86 (`E2.1.Micro`) both work with nothing to compile.
