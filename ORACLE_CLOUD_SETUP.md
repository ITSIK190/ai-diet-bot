# Oracle Cloud Free Tier Setup Guide for ai_diet_bot

## Step 1: Sign Up
1. Go to https://www.oracle.com/cloud/free/
2. Click "Start for free"
3. Create account (credit card required for verification, won't be charged)
4. Verify email and set up billing (you won't be charged for free tier)

## Step 2: Create ARM VM Instance
1. Go to https://cloud.oracle.com/compute/instances
2. Click "Create instance"
3. Name: diet-bot
4. Image: Canonical Ubuntu 22.04
5. Shape: Ampere A1 (ARM) — select 4 OCPUs, 24GB RAM (free tier)
6. Boot volume: 200GB (free tier max)
7. Generate SSH keys (or upload your own)
8. Click Create

## Step 3: Configure Security Rules
1. Go to your instance → Virtual Cloud Network → Security Lists
2. Add Ingress Rule:
   - Source: 0.0.0.0/0
   - Protocol: TCP
   - Port: 22 (SSH)

## Step 4: Connect via SSH
```bash
ssh -i ~/.ssh/your-key ubuntu@<your-instance-public-ip>
```

## Step 5: Install Dependencies
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install python3.11 python3.11-venv python3-pip git -y
```

## Step 6: Clone and Setup
```bash
git clone https://github.com/ITSIK190/ai-diet-bot.git
cd ai_diet_bot
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Step 7: Configure Environment
```bash
cp .env.example .env
nano .env
# Add your TELEGRAM_BOT_TOKEN and OPENROUTER_API_KEY
```

## Step 8: Run with systemd (auto-restart)
Create service file:
```bash
sudo nano /etc/systemd/system/diet-bot.service
```

Paste:
```
[Unit]
Description=Diet Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/ai_diet_bot
ExecStart=/home/ubuntu/ai_diet_bot/venv/bin/python bot.py
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl daemon-reload
sudo systemctl enable diet-bot
sudo systemctl start diet-bot
sudo systemctl status diet-bot
```

## Step 9: Monitor Logs
```bash
sudo journalctl -u diet-bot -f
```

## Useful Commands
```bash
# Restart bot
sudo systemctl restart diet-bot

# Stop bot
sudo systemctl stop diet-bot

# View logs
sudo journalctl -u diet-bot -n 50

# Update from git
cd ~/ai_diet_bot && git pull && sudo systemctl restart diet-bot
```

## Notes
- Your bot runs 24/7 with no sleep
- Free tier: 4 ARM cores, 24GB RAM, 200GB storage
- Auto-restarts on crash
- Auto-starts on server reboot
- Update with: git pull && sudo systemctl restart diet-bot
