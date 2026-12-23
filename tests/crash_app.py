"""Test-only `desk` that dies right after a supplier has stored its reply.

CRASH_AFTER is the number of replies to survive. SENT_LOG collects every message that went out. Each
draft gets a random reference, so writing a message a second time would show.
"""

import json
import os
import random
import string
import sys
from pathlib import Path

from negotiation_desk import runs
from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.cli import main
from negotiation_desk.suppliers.simulator import SupplierSimulator


class CrashingSimulator(SupplierSimulator):
    sent = 0

    async def send(self, message):
        with Path(os.environ["SENT_LOG"]).open("a") as log:
            log.write(json.dumps([message.message_id, message.action.message]) + "\n")
        reply = await super().send(message)
        CrashingSimulator.sent += 1
        if CrashingSimulator.sent == int(os.environ.get("CRASH_AFTER", "-1")):
            os._exit(9)
        return reply


class UniqueRuleBot(RuleBot):
    async def draft(self, view, feedback):
        action, usage = await super().draft(view, feedback)
        reference = "".join(random.choices(string.ascii_lowercase, k=12))
        return action.model_copy(update={"message": f"{action.message} Ref {reference}."}), usage


runs.SupplierSimulator = CrashingSimulator
runs.RuleBot = UniqueRuleBot
if __name__ == "__main__":
    sys.exit(main())
