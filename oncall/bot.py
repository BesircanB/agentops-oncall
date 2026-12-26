"""Telegram bot: shows each diagnosis and runs the fix only after approval.

It asks Telegram for news, so nothing on the internet can connect to it. Only
the one chat from the Secret can decide, and every incident only once.
"""

import json
import logging
import os
import threading
import time

import httpx2
import redis

import actions
import jobs
from diagnosis import Diagnosis

log = logging.getLogger("oncall.bot")

APPROVAL_SECONDS = 30 * 60  # after that the cluster may look different
COOLDOWN_SECONDS = 120  # alerts need a moment to notice that it is fixed


class Telegram:
    def __init__(self, token: str, chat: int):
        self.url, self.chat = f"https://api.telegram.org/bot{token}", chat
        self.http = httpx2.Client(timeout=40)

    def call(self, method: str, **body) -> dict:
        try:
            r = self.http.post(f"{self.url}/{method}", json=body)
            answer = r.json()
        except (httpx2.HTTPError, ValueError) as e:
            # "from None": the original error contains the URL with the token.
            raise RuntimeError(f"Telegram {method}: {type(e).__name__}") from None
        if not answer.get("ok"):
            raise RuntimeError(f"Telegram {method}: {answer.get('description')}")
        return answer["result"]

    def send(self, text: str, buttons: list | None = None) -> int:
        body = {"chat_id": self.chat, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if buttons:
            body["reply_markup"] = {"inline_keyboard": [buttons]}
        return self.call("sendMessage", **body)["message_id"]

    def edit(self, message: int, text: str) -> None:
        """Changes the text and removes the buttons."""
        self.call(
            "editMessageText",
            chat_id=self.chat,
            message_id=message,
            text=text[:4000],
            link_preview_options={"is_disabled": True},
        )


def as_text(result: dict) -> str:
    # Plain text on purpose: the AI's words can't add formatting or hide a link.
    d = Diagnosis.model_validate(result["diagnosis"])
    job = result["job"]
    lines = [
        f"🔴 Incident in {job['namespace']}: {job['alertname']}",
        "",
        f"Cause: {d.root_cause}",
        "",
        "Evidence:",
        *(f"• {e[:250]}" for e in d.evidence[:4]),
        "",
        f"Suggested fix: {actions.describe(d)}",
        d.explanation,
        "",
        f"Confidence: {d.confidence} · {result['seconds']:.0f} s · {len(result['tools_used'])} checks · ${result['cost_usd']:.4f}",
    ]
    return "\n".join(lines)


class Bot:
    def __init__(self, telegram, store, k8s):
        self.telegram, self.store, self.k8s = telegram, store, k8s

    # --- a new diagnosis arrives from the agent ---

    def announce(self, result: dict) -> None:
        d, text, buttons = Diagnosis.model_validate(result["diagnosis"]), as_text(result), None
        if d.action != "none":
            try:
                actions.check(d)
                buttons = [
                    {"text": "✅ Approve", "callback_data": f"approve:{result['id']}"},
                    {"text": "❌ Reject", "callback_data": f"reject:{result['id']}"},
                ]
            except actions.NotAllowed as e:
                text += f"\n\n⛔ No approve button: {e}."
        # Stored here, so a button press can only choose what was shown.
        self.store.set(f"proposal:{result['id']}", json.dumps(result), ex=APPROVAL_SECONDS)
        self.telegram.send(text, buttons)
        log.info("%s sent to Telegram, suggested: %s", result["id"], d.action)

    # --- a button was pressed ---

    def pressed(self, query: dict) -> None:
        message = query.get("message") or {}
        if query["from"]["id"] != self.telegram.chat or message.get("chat", {}).get("id") != self.telegram.chat:
            log.warning("ignored a button press from user %s", query["from"]["id"])
            return
        decision, _, incident = query.get("data", "").partition(":")
        if decision not in ("approve", "reject"):
            return
        stored = self.store.get(f"proposal:{incident}")
        if not stored:
            self.answer(query, "Too old")
            self.telegram.edit(message["message_id"], f"{message.get('text', '')}\n\n⌛ Too old to approve. Nothing was changed.")
            return
        # Redis lets only the first press through, also after a double tap.
        if not self.store.set(f"decision:{incident}", decision, nx=True, ex=7 * 24 * 3600):
            self.answer(query, "Already decided")
            return
        self.answer(query, "Working on it" if decision == "approve" else "Rejected")
        result = json.loads(stored)
        log.info("%s: %s", incident, decision)
        if decision == "reject":
            self.telegram.edit(message["message_id"], f"{as_text(result)}\n\n❌ Rejected. Nothing was changed.")
        else:
            self.fix(result, message["message_id"])

    def answer(self, query: dict, text: str) -> None:
        try:
            self.telegram.call("answerCallbackQuery", callback_query_id=query["id"], text=text)
        except RuntimeError as e:  # only the small popup; never stop a fix for it
            log.warning("%s", e)

    def fix(self, result: dict, message: int) -> None:
        d, text = Diagnosis.model_validate(result["diagnosis"]), as_text(result)
        what, started = actions.describe(d), time.monotonic()
        self.telegram.edit(message, f"{text}\n\n⏳ Approved. {what}…")
        try:
            actions.execute(d, self.k8s)
            healthy, state = actions.wait_until_healthy(d, self.k8s)
        except Exception as e:
            log.error("%s: fix failed: %r", result["id"], e)
            self.telegram.edit(message, f"{text}\n\n⚠️ Approved, but it failed: {str(e)[:300]}")
            return
        log.info("%s: healthy=%s, %s", result["id"], healthy, state)
        if healthy:
            self.store.set(f"open:{result['job']['namespace']}", result["id"], ex=COOLDOWN_SECONDS)
            end = f"🟢 Fixed in {time.monotonic() - started:.0f} s: {what}. {state}."
        else:
            end = f"⚠️ {what}: done, but it is still not healthy. {state}."
        self.telegram.edit(message, f"{text}\n\n{end}")

    def listen(self) -> None:
        offset = 0
        while True:
            try:
                updates = self.telegram.call("getUpdates", offset=offset, timeout=25, allowed_updates=["callback_query"])
            except RuntimeError as e:
                log.warning("%s", e)
                time.sleep(5)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    if "callback_query" in update:
                        self.pressed(update["callback_query"])
                except Exception:
                    log.exception("could not handle a button press")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("pika", "httpx2"):  # httpx2 would log the URL with the bot token
        logging.getLogger(noisy).setLevel(logging.WARNING)
    bot = Bot(
        Telegram(os.environ["TELEGRAM_BOT_TOKEN"], int(os.environ["TELEGRAM_CHAT_ID"])),
        redis.from_url(os.environ["REDIS_URL"], socket_timeout=5),
        actions.Kubernetes(),
    )
    threading.Thread(target=bot.listen, daemon=True).start()
    log.info("waiting for diagnoses")
    jobs.work(jobs.connect(os.environ["AMQP_URL"]), jobs.DIAGNOSES, bot.announce)


if __name__ == "__main__":
    main()
