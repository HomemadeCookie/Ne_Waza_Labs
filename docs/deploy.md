# Put Ne Waza Labs on the demo server

For a first deployment. **Finish Nightfall's guide first.** Nightfall's setup runs the HTTPS proxy, the AI model and the network that Ne Waza shares, so Ne Waza can't be reached without it.

**Where to type:** in the Google Cloud console, open Compute Engine > VM instances and press **SSH** beside the server. Every command below runs in that window, not on your laptop.

## 1. Download the code

This repo is public, so the server needs no key.

```bash
git clone https://github.com/HomemadeCookie/Ne_Waza_Labs.git ~/ne-waza
cd ~/ne-waza
```

## 2. Create the settings file

```bash
./scripts/make-server-env.sh
```

It prints two tokens, which work like passwords. Save them in your password manager. The **operator** token lets you change what the host knows. The **organizer** token shows the mood and topics of questions. They are stored in `backend/.env`, which never goes to GitHub.

## 3. Start Ne Waza

```bash
sudo docker compose up -d --build
curl http://127.0.0.1:8100/health
```

The first start takes a few minutes. Look for `"stt_ready":true` in the last line, which means that voice works. If you see "Connection reset", wait ten seconds and run the `curl` line again.

## 4. Give it a web address

This builds a free address from the server's IP and adds it to Nightfall's proxy:

```bash
IP=$(curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip)
SITE=newaza.${IP//./-}.sslip.io
cd ~/nightfall
sudo mkdir -p deploy/caddy/sites
printf '%s {\n\treverse_proxy ne-waza:8000\n}\n' "$SITE" | sudo tee deploy/caddy/sites/ne-waza.caddy
sudo docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
echo "Open https://$SITE"
```

If the server's IP changes, run this step again.

## 5. Check it

Open the address it printed, on your laptop or phone. The first visit can take a minute while the HTTPS certificate is issued.

1. The page should say **Live model (qwen2.5:1.5b)**.
2. Type "When was Harbor & Hearth founded?". The answer should be 2014.
3. Hold **Hold to talk**, allow the microphone, and ask the same question aloud.

Anyone with the address can ask questions, so share it only with people you want to see the demo.

## Before a demo

- Ask one question a few minutes early, because the first answer also loads the model.
- **Rehearse your exact questions.** The model is small and sometimes makes things up. In a test it invented a wholesale price and wrongly told a guest that a drink was dairy-free.
- For answers that come only from the saved facts, run this from `~/ne-waza`. It matches keywords instead of using the AI:

  ```bash
  sed -i 's/^LLM_PROVIDER=.*/LLM_PROVIDER=fixture/' backend/.env
  sudo docker compose up -d
  ```

  To go back to the AI, run it again with `hosted` in place of `fixture`.

## Everyday use

Run these from `~/ne-waza`.

| To do this | Run |
| --- | --- |
| Save credit after a demo | Press **Stop** on the server in the Google Cloud console |
| Get ready for a demo | Press **Start** there. Ne Waza starts by itself |
| Update after changing the code | `git pull && sudo docker compose up -d --build` |
| See what went wrong | `sudo docker compose logs --tail 50` |
| Restart it | `sudo docker compose restart` |
| See your tokens again | `grep TOKENS backend/.env` (the part before each `:`) |

`sudo docker compose down` keeps your data. **Never add `-v`**, which deletes the saved facts and analytics.
