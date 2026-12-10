"""Run the moderation bot on an Amp Box, with classification hosted on Cmpnd.

Every 5 minutes the poller asks JobPostingGateway for new messages, runs the
`discord-mod` program on Cmpnd for each one, and hands the result back to the
gateway, which moves, flags, or deletes the message. It also serves a small JSON
status page on $PORT, which the Box needs to see the service as up.

On the first run, with no processed-message file yet, it records the messages
already in the channels as processed without classifying them, so a fresh Box
never moderates history the old deployment already handled.
"""

import asyncio
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cmpnd

from discord_mod.gateways.job_posting_gateway import JobPostingGateway

logger = logging.getLogger("discord_mod.poller")

PROGRAM = cmpnd.ProgramAddress.parse(os.environ.get("CMPND_PROGRAM", "discord-mod"))
POLL_SECONDS = 300

status: dict = {"program": str(PROGRAM), "last_poll": None, "last_error": None, "classified": 0}


async def poll_once(gateway: JobPostingGateway, client: cmpnd.Client) -> None:
    inputs = await gateway.get_pipeline_inputs()
    store = gateway.processed_store
    if not store.path.exists():
        # The gateway returns [] when Discord refuses a fetch, so wait for real
        # messages before writing the file that ends the first run.
        if inputs:
            store.mark_batch_processed({item["_meta"]["message_id"] for item in inputs})
            logger.info(f"First run: recorded {len(inputs)} existing messages as processed")
        return

    for item in inputs:
        meta = item["_meta"]
        try:
            result = await asyncio.to_thread(
                client.run_deployment,
                PROGRAM,
                metadata={"discord.message_id": meta["message_id"], "discord.channel_id": meta["channel_id"]},
                **gateway.extract_pipeline_kwargs(item),
            )
            output = {"intent": result.intent, "action": result.action, "reason": result.reason}
            await gateway.on_complete(item, output)
            status["classified"] += 1
        except Exception as e:
            # The message stays unprocessed, so the next poll tries it again.
            logger.error(f"Failed to moderate message {meta['message_id']}: {e}", exc_info=True)
            status["last_error"] = f"{type(e).__name__}: {e}"


async def run() -> None:
    data_dir = Path(os.environ.get("AMP_DEPLOYMENT_DATA_DIRECTORY", "."))
    os.environ.setdefault("PROCESSED_MESSAGES_PATH", str(data_dir / "processed_messages.json"))

    gateway = JobPostingGateway()
    while True:
        # Keep serving the status page while a setting is missing, so the error shows there.
        try:
            gateway.setup()
            break
        except RuntimeError as e:
            status["last_error"] = str(e)
            await asyncio.sleep(60)
    status["dry_run"] = gateway.dry_run
    client = cmpnd.Client()

    while True:
        started = time.monotonic()
        try:
            await poll_once(gateway, client)
        except Exception as e:
            logger.error(f"Poll failed: {e}", exc_info=True)
            status["last_error"] = f"{type(e).__name__}: {e}"
        gateway.processed_store.flush()
        status["last_poll"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        await asyncio.sleep(max(0, POLL_SECONDS - (time.monotonic() - started)))


class StatusHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps(status).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        pass


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), StatusHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asyncio.run(run())


if __name__ == "__main__":
    main()
