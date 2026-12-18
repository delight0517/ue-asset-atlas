"""Discord feedback inbox. No code execution or automatic source edits."""
import argparse
import hashlib
import io
import os
from contextlib import contextmanager
from pathlib import Path
import sqlite3

MAX_FEEDBACK = 8000
MAX_PROPOSAL = 65536


def default_db():
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "AtlasPainterFeedback" / "feedback.sqlite3"


@contextmanager
def database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS feedback (
            id TEXT PRIMARY KEY, author TEXT NOT NULL, body TEXT NOT NULL,
            notified INTEGER NOT NULL DEFAULT 0, proposal TEXT, digest TEXT,
            state TEXT NOT NULL DEFAULT 'received')""")
        with db:
            yield db
    finally:
        db.close()


def receive(path, message_id, author, body):
    with database(path) as db:
        cursor = db.execute(
            "INSERT OR IGNORE INTO feedback(id,author,body) VALUES(?,?,?)",
            (str(message_id), str(author), body[:MAX_FEEDBACK]))
        return cursor.rowcount == 1


def get_item(path, item_id):
    with database(path) as db:
        row = db.execute("SELECT * FROM feedback WHERE id=?", (str(item_id),)).fetchone()
        return dict(row) if row else None


def propose(path, item_id, proposal):
    if not proposal.strip() or len(proposal.encode("utf-8")) > MAX_PROPOSAL:
        raise ValueError("Proposal must be nonempty and at most 64 KiB")
    digest = hashlib.sha256(proposal.encode("utf-8")).hexdigest()
    with database(path) as db:
        cursor = db.execute("UPDATE feedback SET proposal=?,digest=?,state='pending_review' WHERE id=?",
                            (proposal, digest, str(item_id)))
        if cursor.rowcount != 1:
            raise ValueError("Unknown feedback ID")
    return digest


def decide(path, item_id, digest, approve):
    state = "approved" if approve else "rejected"
    with database(path) as db:
        cursor = db.execute(
            "UPDATE feedback SET state=? WHERE id=? AND digest=? AND state='pending_review'",
            (state, str(item_id), digest))
        return cursor.rowcount == 1


def mark_notified(path, item_id):
    with database(path) as db:
        db.execute("UPDATE feedback SET notified=1 WHERE id=?", (str(item_id),))


def list_items(path, state=None):
    with database(path) as db:
        query = "SELECT * FROM feedback"
        args = ()
        if state:
            query += " WHERE state=?"
            args = (state,)
        return [dict(r) for r in db.execute(query + " ORDER BY rowid DESC LIMIT 100", args)]


def in_feedback_channel(channel, channel_id):
    """True for the feedback text channel, or a post/thread inside that forum channel."""
    return channel.id == channel_id or getattr(channel, "parent_id", None) == channel_id


def feedback_text(content, attachment_names=()):
    """Message text plus attachment names, so screenshot-only reports are kept."""
    names = [str(n)[:120] for n in attachment_names][:10]
    text = (content or "").strip()
    if names:
        text = (text + "\n" if text else "") + "[attachments] " + ", ".join(names)
    return text


def run_bot(path):
    import discord
    from discord import app_commands

    token = os.environ["ATLAS_DISCORD_BOT_TOKEN"]
    owner_id = int(os.environ["ATLAS_DISCORD_OWNER_ID"])
    guild_id = int(os.environ["ATLAS_DISCORD_GUILD_ID"])
    channel_id = int(os.environ["ATLAS_DISCORD_CHANNEL_ID"])
    if not token or min(owner_id, guild_id, channel_id) <= 0:
        raise ValueError("Bot token and positive owner, guild and channel IDs are required")

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())
    tree = app_commands.CommandTree(client)
    guild = discord.Object(id=guild_id)

    @client.event
    async def on_ready():
        if not getattr(client, "commands_synced", False):
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
            client.commands_synced = True
        print("Atlas feedback bot ready", flush=True)

    @client.event
    async def on_message(message):
        if (message.author.bot or not message.guild or message.guild.id != guild_id
                or not in_feedback_channel(message.channel, channel_id)):
            return
        body = feedback_text(message.content, [a.filename for a in message.attachments])
        if not body or not receive(path, message.id, message.author.id, body):
            return
        try:
            owner = await client.fetch_user(owner_id)
            await owner.send("New Atlas Painter feedback " + str(message.id) + "\n" +
                             discord.utils.escape_mentions(body[:300]) + "\n" + message.jump_url)
            mark_notified(path, message.id)
        except discord.HTTPException:
            print("Owner notification failed for feedback", message.id, flush=True)

    async def owner_only(interaction):
        if interaction.user.id != owner_id:
            await interaction.response.send_message("Owner approval required.", ephemeral=True)
            return False
        return True

    @tree.command(name="atlas_review", description="Review a proposed fix privately")
    async def review(interaction: discord.Interaction, feedback_id: str):
        if not await owner_only(interaction):
            return
        item = get_item(path, feedback_id)
        if not item:
            await interaction.response.send_message("Feedback not found.", ephemeral=True)
            return
        data = ("State: " + item["state"] + "\nSHA-256: " + str(item["digest"]) +
                "\nFeedback:\n" + item["body"] + "\nProposed change:\n" +
                (item["proposal"] or "No proposal yet.")).encode("utf-8")
        await interaction.response.send_message("Review attached. Approve only the displayed digest.",
            file=discord.File(io.BytesIO(data), filename="atlas-review.txt"), ephemeral=True)

    @tree.command(name="atlas_approve", description="Approve the exact reviewed proposal")
    async def approve(interaction: discord.Interaction, feedback_id: str, digest: str):
        if not await owner_only(interaction):
            return
        ok = decide(path, feedback_id, digest, True)
        await interaction.response.send_message("Approved for scoped review and implementation." if ok
                                                else "Stale or unknown proposal.", ephemeral=True)

    @tree.command(name="atlas_reject", description="Reject the exact reviewed proposal")
    async def reject(interaction: discord.Interaction, feedback_id: str, digest: str):
        if not await owner_only(interaction):
            return
        ok = decide(path, feedback_id, digest, False)
        await interaction.response.send_message("Rejected." if ok else "Stale or unknown proposal.", ephemeral=True)

    @tree.command(name="atlas_inbox", description="List recent feedback IDs and states privately")
    async def inbox(interaction: discord.Interaction):
        if not await owner_only(interaction):
            return
        items = list_items(path)[:20]
        await interaction.response.send_message("\n".join(r["id"] + " · " + r["state"] for r in items)
                                                or "Inbox empty.", ephemeral=True)

    client.run(token, log_handler=None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=default_db())
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bot")
    listing = sub.add_parser("list")
    listing.add_argument("--state")
    p = sub.add_parser("propose")
    p.add_argument("id")
    p.add_argument("file", type=Path)
    show = sub.add_parser("show")
    show.add_argument("id")
    args = parser.parse_args()
    if args.command == "bot":
        run_bot(args.db)
    elif args.command == "propose":
        print(propose(args.db, args.id, args.file.read_text(encoding="utf-8")))
    elif args.command == "show":
        print(get_item(args.db, args.id))
    else:
        for row in list_items(args.db, args.state):
            print(row["id"], row["state"], row["digest"] or "")


if __name__ == "__main__":
    main()
