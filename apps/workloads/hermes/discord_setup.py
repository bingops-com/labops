#!/usr/bin/env python3
"""Check or enable the bot's required intent through Discord's supported API.

Only --apply changes application flags. Vault and bot credentials stay in memory.
"""
import argparse
import base64
import json
import re
import subprocess
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
CONTENT_FLAGS = (1 << 18) | (1 << 19)
LIMITED_CONTENT_FLAG = 1 << 19


def reconcile_application(request, expected_id, apply=False):
    app = request("GET", None)
    if str(app["id"]) != str(expected_id):
        raise ValueError("vault token belongs to a different application")
    flags = int(app.get("flags", 0))
    changed = False
    if apply and not flags & CONTENT_FLAGS:
        app = request("PATCH", {"flags": flags | LIMITED_CONTENT_FLAG})
        changed = True
    return dict(application_id=str(app["id"]),
                message_content_intent_enabled=bool(int(app.get("flags", 0)) & CONTENT_FLAGS),
                public_bot=app.get("bot_public"), changed=changed)


def resend_login(request, logs, owner_id):
    """Explicit owner-requested resend; verification codes never enter stdout."""
    if "wrote OpenAI Codex credentials" in logs:
        return dict(sent=False, already_authorized=True)
    codes = re.findall(r"user_code=([^\s]+)", logs)
    if not codes or "login timed out" in logs:
        raise ValueError("no active OAuth challenge")
    dm = request("POST", {"recipient_id": str(owner_id)}, "/users/@me/channels")
    message = request("POST", {
        "content": "🔐 **Connexion initiale Hubertnetes · labprod**\n"
                   "Renvoi demandé par le propriétaire.\n\n"
                   "1. Ouvre https://auth.openai.com/codex/device\n"
                   "2. Saisis ce code : **" + codes[-1] + "**\n"
                   "3. Vérifie ton compte ChatGPT/Codex et approuve Hermes.\n\n"
                   "Ce code est temporaire. Ne le partage pas. Confirme ensuite la connexion dans ta conversation Codex.",
        "allowed_mentions": {"parse": []},
    }, "/channels/" + dm["id"] + "/messages")
    return dict(sent=True, recipient_id=str(owner_id), message_id=message["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resend-login", action="store_true", help="Send the current OAuth prompt to the configured owner by Discord DM")
    parser.add_argument("--context", default="labprod")
    args = parser.parse_args()
    config = yaml.safe_load((ROOT/"clusters/labprod/briefings.yaml").read_text())
    manifests = list(yaml.safe_load_all((ROOT/"clusters/labprod/secrets.yaml").read_text()))
    secret_id = next(item["bwSecretId"] for manifest in manifests if manifest["spec"]["secretName"] == "hermes-discord"
                     for item in manifest["spec"]["map"] if item["secretKeyName"] == "DISCORD_BOT_TOKEN")
    result = subprocess.run(["kubectl", "--context", args.context, "-n", "argocd-system", "get", "secret", "bw-auth-token",
                             "-o", "json", "--request-timeout=15s"], capture_output=True, check=True, timeout=20)
    machine_token = base64.b64decode(json.loads(result.stdout)["data"]["token"]).decode()
    from bitwarden_sdk import BitwardenClient
    client = BitwardenClient()
    login = client.auth().login_access_token(machine_token)
    if not login.success or not login.data.authenticated:
        raise RuntimeError("Bitwarden authentication unavailable")
    result = client.secrets().get(secret_id)
    if not result.success:
        raise RuntimeError("named bot token unavailable")
    token = result.data.value.strip()

    def request(method, payload, path="/applications/@me"):
        headers = {"Authorization": "Bot " + token, "User-Agent": "DiscordBot (https://github.com/bingops-com/labops, 1.0)"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request("https://discord.com/api/v10" + path, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.load(response)

    state = reconcile_application(request, config["discord"]["application_id"], apply=args.apply)
    if args.resend_login:
        logs = subprocess.run(["kubectl", "--context", args.context, "-n", "hermes", "logs", "deployment/hermes-agent",
                               "-c", "auth-device-login", "--tail=40", "--request-timeout=15s"],
                              capture_output=True, text=True, check=True, timeout=20)
        state["login_notice"] = resend_login(request, logs.stdout, config["discord"]["owner_id"])
    print(json.dumps(state))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Discord setup failed ({type(error).__name__}); credential output suppressed.") from None
