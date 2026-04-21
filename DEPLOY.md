# Deploy to Hugging Face Spaces

This folder is a self-contained Hugging Face Space. It contains everything the
Space needs (`app.py` entry point, `app/` package, `requirements.txt`,
frontmatter `README.md`). You do **not** push the outer repo — push the
contents of this folder as the Space's root.

---

## Option A — One-command Python upload (recommended)

From Windows PowerShell inside the outer repo:

```powershell
# 1. Activate venv and install the hub client if not already present
.\.venv\Scripts\Activate.ps1
pip install "huggingface-hub>=0.23,<1.0"

# 2. Log in (pastes your HF token; the one you used for the Modal hf-token
#    secret works, as long as it has "write" scope)
huggingface-cli login

# 3. Run the uploader
python deploy\huggingface_space\push_to_hub.py --space-name voice-clone-cloud
```

The script will:

1. Create the Space `waltertse980/voice-clone-cloud` with SDK `gradio` if it
   doesn't exist.
2. Upload every file under `deploy/huggingface_space/` to the Space root.
3. Print the public URL.

Re-running the script updates the Space (files are overwritten).

---

## Option B — Git push

```powershell
# 1. Log in
huggingface-cli login

# 2. Clone the (empty) Space repo the web UI created for you
cd $env:TEMP
git clone https://huggingface.co/spaces/waltertse980/voice-clone-cloud
cd voice-clone-cloud

# 3. Copy the Space contents on top of the clone
Copy-Item -Recurse -Force `
  "D:\Users\bimpublic\Desktop\Walter Local\Other\EDUHK\6138 Voice Clone\voice-clone-cloud\voice-clone-cloud\deploy\huggingface_space\*" .

# 4. Commit and push
git add .
git commit -m "Initial deploy"
git push
```

If `git push` asks for a password, paste your HF **access token** (not your
account password).

---

## Required secrets

After the first push, open:

```
https://huggingface.co/spaces/waltertse980/voice-clone-cloud/settings
```

Scroll to **Variables and secrets** → **New secret** and add:

| Name | Required | Value |
|---|---|---|
| `MINIMAX_API_KEY` | yes | The rotated key in your local `.env` |
| `CHATTERBOX_API_BASE_URL` | yes | `https://waltertse980--zhoumian-chatterbox-tts-chatterboxservice-api.modal.run` |
| `MINIMAX_GROUP_ID` | optional | only if your MiniMax account/region requires it |
| `CHATTERBOX_API_KEY` | optional | only if you later add auth to the Modal endpoint |

Saving a secret restarts the Space automatically.

---

## Public URL

Once the build turns green, share this URL with your classmates:

```
https://waltertse980-voice-clone-cloud.hf.space
```

The Space stays live as long as the repo exists. Free CPU hardware is fine —
all heavy inference runs on Modal + MiniMax, the Space only runs the Gradio
client.

---

## Troubleshooting

- **Build logs**: Space page → **Logs** tab → **Build** subtab.
- **Runtime logs** (after build succeeds): **Logs** → **Container**.
- **"Cantonese unavailable" banner**: `MINIMAX_API_KEY` secret is missing or
  wrong. Re-check it under Settings.
- **"Chatterbox offline"**: Modal endpoint cold-starting. First request after
  idle takes ~30 s. Retry after a minute.
- **Space stuck building**: push an empty commit (`git commit --allow-empty
  -m restart && git push`) or toggle **Factory reboot** in settings.
