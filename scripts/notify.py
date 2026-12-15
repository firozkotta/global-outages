#!/usr/bin/env python3
"""Evaluate published outages and deliver a durable, deduplicated alert outbox.

Default execution is a dry run. Actual delivery requires --deliver and an enabled
destination in config/notifications.json. Credentials are read only from the
workflow environment and are never stored in the ledger or site artifact.
"""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path

try:
    from . import alert_rules as rules
    from .alert_github import Client, DeliveryError
    from .alert_store import Ledger
    from .scan import ROOT, UTC, atomic_json, date, iso, load_json, request
except ImportError:
    import alert_rules as rules
    from alert_github import Client, DeliveryError
    from alert_store import Ledger
    from scan import ROOT, UTC, atomic_json, date, iso, load_json, request


def deliver_pending(state, client, config, persist, now):
    """Freeze batch membership before POST; new observations cannot change retries."""
    accepted = []
    if not state["outbox"]:
        return accepted
    number = client.ensure_inbox(state, persist)
    for _ in range(config["max_deliveries_per_run"]):
        if not state["outbox"]: break
        if not state.get("inflight"):
            batch = state["outbox"][:config["max_events_per_delivery"]]
            state["inflight"] = {"event_ids":[e["id"] for e in batch], "id":rules.batch_id(batch), "created_at":iso(now)}
            persist()
        pending = {e["id"]:e for e in state["outbox"]}
        try:
            batch = [pending[key] for key in state["inflight"]["event_ids"]]
        except KeyError:
            raise DeliveryError("In-flight delivery state is inconsistent; refusing to drop alerts") from None
        if rules.batch_id(batch) != state["inflight"]["id"]:
            raise DeliveryError("In-flight batch identity changed")
        receipt = client.send(number, batch)
        if not receipt.get("id") or not receipt.get("url"):
            raise DeliveryError("Destination did not provide a verifiable delivery receipt")
        record = {"batch_id":state["inflight"]["id"], "event_ids":state["inflight"]["event_ids"], "accepted_at":iso(now), "receipt":receipt}
        state["deliveries"].append(record)
        ids = set(state["inflight"]["event_ids"])
        state["outbox"] = [e for e in state["outbox"] if e["id"] not in ids]
        state.update(inflight=None, last_delivery_at=iso(now), last_error=None, retry_not_before=None)
        persist()
        accepted.append(record)
    return accepted


def safe_error(exc):
    if isinstance(exc, DeliveryError): return str(exc)
    if isinstance(exc, RuntimeError): return "Notification persistence failed; queued deliveries require reconciliation"
    return "Notification evaluation or delivery failed (" + type(exc).__name__ + "); no credentials or response bodies are logged"


def summary(state, config, *, dry_run=False):
    report = {"enabled":config["enabled"], "channel":config["channel"], "dry_run":dry_run,
              "last_evaluated_at":state["last_evaluated_at"], "last_snapshot_at":state["last_snapshot_at"],
              "pending_events":len(state["outbox"]), "last_channel_acceptance_at":state["last_delivery_at"],
              "last_error":state["last_error"], "retry_not_before":state.get("retry_not_before"), "inbox_url":state["channel_state"].get("issue_url")}
    print(json.dumps(report, indent=2))
    if not dry_run and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            out.write("## Alert delivery\n\n")
            out.write(f"Channel: {config['channel']}; pending events: {len(state['outbox'])}.\n\n")
            out.write(f"Last verified channel acceptance: {state['last_delivery_at'] or 'none'}. This does not confirm email delivery or human receipt.\n\n")
            if state["last_error"]: out.write(state["last_error"]+"\n\n")
            if report["inbox_url"]: out.write(f"[Notification inbox]({report['inbox_url']})\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/notifications.json")
    parser.add_argument("--snapshot", type=Path, help="Local snapshot for a read-only preview")
    parser.add_argument("--state-file", type=Path, default=ROOT / ".alert-state/notifications.json")
    parser.add_argument("--deliver", action="store_true")
    parser.add_argument("--test", action="store_true", help="Include an explicitly labeled delivery test")
    args = parser.parse_args()
    config = load_json(args.config, {})
    rules.validate_config(config)
    if args.deliver and not config["enabled"]:
        print("Notifications are disabled: a destination must be selected and enabled.")
        return 0
    if args.deliver and (args.snapshot or os.environ.get("GITHUB_REPOSITORY") != config["repository"]):
        raise ValueError("Live delivery must run in the configured repository workflow against public data")
    ledger = Ledger(args.state_file) if args.deliver else None
    if ledger: ledger.restore()
    state = rules.validate_state(load_json(args.state_file, rules.initial_state()))
    now = datetime.now(UTC)
    snapshot, snapshot_error = None, None
    try:
        if args.snapshot:
            snapshot = load_json(args.snapshot, {})
        else:
            settings = {"timeout_seconds":config["request_timeout_seconds"], "retries":1}
            snapshot = json.loads(request(config["snapshot_url"] + "?alert_check=" + str(int(now.timestamp())), settings))
        rules.validate_snapshot(snapshot, now)
    except Exception:
        snapshot, snapshot_error = None, "The published snapshot could not be fetched or validated. Provider health is unknown."
    conclusion = os.environ.get("ALERT_SCAN_CONCLUSION", "")
    failure = f"The main-branch scan/deploy workflow finished with status {conclusion}. Check repository Actions for details." if conclusion in {"failure", "timed_out", "cancelled", "action_required"} else None
    state = rules.evaluate(snapshot, state, config, now, snapshot_error=snapshot_error, workflow_failure=failure)
    if args.test or os.environ.get("ALERT_SEND_TEST") == "true":
        test_id = os.environ.get("GITHUB_RUN_ID") or "local-preview"
        rules.enqueue_test(state, test_id, now, config["dashboard_url"])
    if not args.deliver:
        summary(state, config, dry_run=True)
        print(json.dumps({"planned_events":state["outbox"]}, indent=2))
        return 0

    def persist():
        atomic_json(args.state_file, state)
        ledger.save()

    # If this checkpoint fails, no notification has been attempted.
    persist()
    if date(state.get("retry_not_before")) and now < date(state["retry_not_before"]):
        summary(state, config)
        return 0
    try:
        client = Client(os.environ.get("GITHUB_TOKEN"), config)
        deliver_pending(state, client, config, persist, now)
        state["last_error"] = None
        persist()
    except Exception as exc:
        state["last_error"] = safe_error(exc)
        if isinstance(exc, DeliveryError) and exc.retry_after_seconds:
            state["retry_not_before"] = iso(now+timedelta(seconds=exc.retry_after_seconds))
        try: persist()
        except Exception: pass  # Previous durable outbox remains retryable.
        summary(state, config)
        return 1
    summary(state, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
