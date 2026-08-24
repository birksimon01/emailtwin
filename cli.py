"""emailtwin CLI.

    python cli.py auth                     one-time Gmail OAuth
    python cli.py ingest --gmail           build corpus from Gmail sent mail
    python cli.py ingest --mbox FILE       build corpus from an mbox export
    python cli.py build                    distill style guide + stats
    python cli.py stats                    corpus summary
    python cli.py draft --text "..."       draft a reply, print to stdout
    python cli.py draft --thread ID --push draft a reply into Gmail Drafts
    python cli.py watch [--once]           poll inbox, file drafts (daemon)
    python cli.py voicepack                export voice pack for Claude in Chrome
    python cli.py export                   export fine-tune JSONL
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import config


def _setup_logging() -> None:
    Path(config.LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(config.LOG_FILE, encoding="utf-8"),
        ],
    )
    logging.getLogger("googleapiclient").setLevel(logging.WARNING)


def cmd_auth(_args) -> int:
    import gmail_client

    return 0 if gmail_client.setup_oauth() else 1


def cmd_ingest(args) -> int:
    from corpus import merge_pairs

    if not args.gmail and not args.mbox:
        print("Nothing to ingest: pass --gmail and/or --mbox FILE", file=sys.stderr)
        return 1
    if not config.MY_ADDRESSES:
        print("Set MY_ADDRESSES in .env first (see .env.example)", file=sys.stderr)
        return 1

    new_pairs = []
    if args.gmail:
        import gmail_client
        import gmail_ingest

        service = gmail_client.build_service()
        new_pairs.extend(gmail_ingest.fetch_sent_pairs(service, limit=args.limit))
    for path in args.mbox or []:
        import mbox_ingest

        new_pairs.extend(mbox_ingest.extract_pairs(path))

    added, total = merge_pairs(new_pairs)
    print(f"Added {added} new pairs (corpus total: {total})")
    print(f"Corpus: {config.PAIRS_PATH}")
    return 0


def cmd_build(args) -> int:
    import style
    from corpus import load_pairs

    pairs = load_pairs()
    if len(pairs) < 20:
        print(
            f"Only {len(pairs)} pairs in the corpus — ingest more first "
            "(50+ recommended, 200+ is better)",
            file=sys.stderr,
        )
        if not args.force:
            return 1
    style.build_style_guide(pairs, max_sample_chars=args.sample_chars)
    print(f"Style guide: {config.STYLE_GUIDE_PATH}")
    print(f"Stats:       {config.STYLE_STATS_PATH}")
    return 0


def cmd_stats(_args) -> int:
    from corpus import corpus_stats, load_pairs

    stats = corpus_stats(load_pairs())
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


def cmd_draft(args) -> int:
    from corpus import load_pairs
    from drafter import IncomingEmail, draft_reply
    from retrieval import Retriever

    retriever = Retriever(load_pairs())

    if args.thread:
        import gmail_client
        import watcher

        service = gmail_client.build_service()
        thread = gmail_client.get_thread(service, args.thread)
        messages = sorted(
            thread.get("messages", []),
            key=lambda m: int(m.get("internalDate", 0)),
        )
        if not messages:
            print("Thread has no messages", file=sys.stderr)
            return 1
        latest = messages[-1]
        incoming = watcher._build_incoming(thread, latest)
        body = draft_reply(incoming, retriever, instruction=args.instruction)
        print(body)
        if args.push:
            headers = gmail_client.headers_dict(latest)
            draft_id = gmail_client.create_reply_draft(
                service,
                thread_id=args.thread,
                to=headers.get("Reply-To") or headers.get("From", ""),
                subject=headers.get("Subject", ""),
                body_text=body,
                in_reply_to=headers.get(
                    "Message-ID", headers.get("Message-Id", "")
                ),
                references=headers.get("References", ""),
            )
            print(f"\n[draft {draft_id} created in Gmail]", file=sys.stderr)
        return 0

    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
    elif args.text:
        text = args.text
    else:
        print("Pass --thread ID, --file PATH, or --text '...'", file=sys.stderr)
        return 1

    incoming = IncomingEmail(
        sender=(args.sender or "").lower(),
        sender_name=args.sender_name or "",
        subject=args.subject or "",
        body=text,
    )
    print(draft_reply(incoming, retriever, instruction=args.instruction))
    return 0


def cmd_watch(args) -> int:
    import watcher

    watcher.run_watch(once=args.once)
    return 0


def cmd_voicepack(args) -> int:
    import voicepack
    from corpus import load_pairs

    voicepack.build_voicepack(load_pairs(), max_examples=args.examples)
    print(f"Voice pack: {config.VOICEPACK_PATH}")
    return 0


def cmd_export(_args) -> int:
    from corpus import load_pairs
    from finetune_export import export_finetune

    n = export_finetune(load_pairs())
    print(f"Wrote {n} training records to {config.FINETUNE_PATH}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="emailtwin", description="Email drafts in your own voice."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("auth", help="one-time Gmail OAuth setup")

    p = sub.add_parser("ingest", help="build the corpus from Gmail and/or mbox")
    p.add_argument("--gmail", action="store_true", help="crawl Gmail sent mail")
    p.add_argument("--mbox", action="append", help="mbox file (repeatable)")
    p.add_argument("--limit", type=int, default=2000,
                   help="max sent messages to examine via Gmail (default 2000)")

    p = sub.add_parser("build", help="distill style guide + stats from corpus")
    p.add_argument("--sample-chars", type=int, default=60_000,
                   help="max chars of examples sent to the model (default 60k)")
    p.add_argument("--force", action="store_true",
                   help="build even with a tiny corpus")

    sub.add_parser("stats", help="print corpus summary")

    p = sub.add_parser("draft", help="draft one reply")
    p.add_argument("--thread", help="Gmail thread id to reply to")
    p.add_argument("--file", help="file containing the incoming email text")
    p.add_argument("--text", help="incoming email text inline")
    p.add_argument("--sender", help="sender address (with --file/--text)")
    p.add_argument("--sender-name", help="sender display name")
    p.add_argument("--subject", help="subject (with --file/--text)")
    p.add_argument("--instruction",
                   help="steer the reply, e.g. 'decline politely'")
    p.add_argument("--push", action="store_true",
                   help="also create the Gmail draft (with --thread)")

    p = sub.add_parser("watch", help="poll inbox and file drafts (daemon)")
    p.add_argument("--once", action="store_true", help="run one cycle and exit")

    p = sub.add_parser("voicepack",
                       help="export voice pack for Claude in Chrome / UTH")
    p.add_argument("--examples", type=int, default=12,
                   help="example exchanges to include (default 12)")

    sub.add_parser("export", help="export fine-tune JSONL from the corpus")

    args = parser.parse_args(argv)
    _setup_logging()

    handlers = {
        "auth": cmd_auth,
        "ingest": cmd_ingest,
        "build": cmd_build,
        "stats": cmd_stats,
        "draft": cmd_draft,
        "watch": cmd_watch,
        "voicepack": cmd_voicepack,
        "export": cmd_export,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
