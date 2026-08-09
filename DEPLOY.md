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

- **Image:** Ubuntu 24.04 (Canonical)
- **Shape:** `VM.Standard.A1.Flex` (ARM), 1 OCPU / 6 GB — well inside the free
  4 OCPU / 24 GB allowance
- **Networking:** accept the default VCN with a public subnet
- **SSH keys:** upload your public key, or let Oracle generate one and
  **download the private key before leaving the page** — it is not shown again

If you get **"Out of host capacity"** — very common for ARM shapes in
Amsterdam and Frankfurt — switch the shape to `VM.Standard.E2.1.Micro` (AMD,
1 OCPU / 1 GB). It's also Always Free, always available, and plenty for this
bot. Retrying A1 at off-peak hours sometimes works, but don't wait on it.

Leave the security list alone. Polling needs outbound only, and the default
already allows that.

## 3. Connect

```bash
chmod 600 ~/Downloads/ssh-key.key
ssh -i ~/Downloads/ssh-key.key ubuntu@<PUBLIC_IP>
```

## 4. Install

```bash
sudo apt update && sudo apt install -y git python3-venv

sudo git clone https://github.com/niyeldeii/tesauilmsbot.git /opt/tesauilmsbot
sudo useradd --system --shell /usr/sbin/nologin --home-dir /opt/tesauilmsbot botuser
sudo chown -R botuser:botuser /opt/tesauilmsbot

sudo -u botuser python3 -m venv /opt/tesauilmsbot/.venv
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
sudo cp /opt/tesauilmsbot/deploy/tesauilmsbot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tesauilmsbot
systemctl status tesauilmsbot
```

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
