"""Discord presentation and interactions attached to Hermes' existing Bot."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

from .core import ACTIONS, PREFIX, channel_name, reconcile_jobs

log = logging.getLogger(__name__)
LABELS = dict(zip(ACTIONS, ("Read more", "Save", "Dismiss", "More like this", "Less like this", "Refresh", "Ask Hermes")))
# Discord rejects text-only Unicode symbols such as ✕ and ↻ as button emoji.
ICONS = dict(zip(ACTIONS, ("🔎", "🔖", "❌", "👍", "👎", "🔄", "💬")))
NONE = discord.AllowedMentions.none()


def attach(bot, config, store):
    runtime = Runtime(bot, config, store)
    bot.add_listener(runtime.on_ready, "on_ready")
    bot.add_listener(runtime.on_interaction, "on_interaction")
    bot.add_listener(runtime.on_message, "on_message")
    # Hermes v0.23.5 wires native handlers after waiting for Discord READY.
    # Future reconnects still use the listener; bootstrap this connection now.
    if bot.is_ready():
        asyncio.create_task(runtime.on_ready(), name="labops-briefing-ready")
    return runtime


def safe(value, limit):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(value)))[:limit]


def embed_for(briefing, channel, item=-1):
    payload = briefing["payload"]
    stamp = datetime.fromtimestamp(briefing["created"], ZoneInfo("Europe/Paris"))
    if item >= 0:
        entry = payload["items"][item]
        embed = discord.Embed(title=safe(entry["title"], 180), description=safe(entry["summary"], 650), url=entry["url"], color=channel.get("color", 0x4F9CF9))
        if entry.get("why"):
            embed.add_field(name="Pourquoi c’est utile", value=safe(entry["why"], 250), inline=False)
        embed.add_field(name="Source", value=f"[Lire la source]({entry['url']})", inline=False)
    else:
        embed = discord.Embed(title=f"{channel.get('emoji', '🗞️')} {channel['title']}", description=safe(payload["summary"], 1000), color=channel.get("color", 0x4F9CF9))
        for i, entry in enumerate(payload["items"]):
            embed.add_field(name=f"{i+1}. {safe(entry['title'], 100)}", value=f"{safe(entry['summary'], 300)}\n[Source]({entry['url']})", inline=False)
    embed.set_author(name="HERMES · DAILY BRIEFING")
    embed.set_footer(text=f"{stamp:%d/%m/%Y · %H:%M} Paris · #{briefing['id']} · labops-briefing:{payload['channel']}")
    return embed


def view_for(briefing, item=-1, *, archive=False):
    view = discord.ui.View(timeout=None)
    for i, action in enumerate(ACTIONS):
        style = discord.ButtonStyle.primary if action == "ask" else discord.ButtonStyle.secondary
        view.add_item(discord.ui.Button(label=LABELS[action], emoji=ICONS[action], style=style,
                                       custom_id=f"ldb:a:{action}:{briefing['id']}:{item}", row=i//5))
    if item == -1 and briefing["payload"]["items"]:
        options = [discord.SelectOption(label=entry["title"][:100], value=str(i)) for i, entry in enumerate(briefing["payload"]["items"])]
        view.add_item(discord.ui.Select(placeholder="Explorer une information…", options=options,
                                       custom_id=f"ldb:select:{briefing['id']}", row=2))
    if not archive:
        key = briefing["channel"]
        view.add_item(discord.ui.Button(label="Historique", custom_id=f"ldb:history:{key}:0", row=3))
        view.add_item(discord.ui.Button(label="Mes favoris", custom_id="ldb:saved:0", row=3))
    return view


class Runtime:
    def __init__(self, bot, config, store):
        self.bot, self.config, self.store = bot, config, store
        self.task = None
        self.ready_lock = asyncio.Lock()
        self.publish_lock = asyncio.Lock()

    def authorized(self, user_id, guild_id):
        return str(user_id) == str(self.config["discord"]["owner_id"]) and str(guild_id) == str(self.config["discord"]["guild_id"])

    async def on_ready(self):
        async with self.ready_lock:
            if self.task and not self.task.done():
                return
            self.task = asyncio.create_task(self.start(), name="labops-briefing-outbox")

    async def start(self):
        while not self.bot.is_closed():
            try:
                await self.ensure_channels()
                from cron import jobs
                await asyncio.to_thread(reconcile_jobs, self.config, jobs)
                await self.run()
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.store.put("runtime_health", dict(last_tick=time.time(), ok=False, error=type(error).__name__))
                log.error("Daily briefing initialization failed: %s", type(error).__name__)
                await asyncio.sleep(30)

    async def ensure_channels(self):
        cfg = self.config["discord"]
        guild = self.bot.get_guild(int(cfg["guild_id"]))
        if guild is None:
            raise ValueError("configured Discord guild is not accessible")
        owner = guild.get_member(int(cfg["owner_id"])) or await guild.fetch_member(int(cfg["owner_id"]))
        overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                      owner: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
                      guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                                           embed_links=True, manage_channels=True, create_public_threads=True, send_messages_in_threads=True)}
        category_id = self.store.get("category_id") or cfg.get("category_id")
        category = guild.get_channel(int(category_id)) if category_id else None
        if category is None:
            existing = [c for c in guild.categories if c.name == cfg["category"]]
            if existing:
                # A crash after creation is recoverable; never adopt a public unrelated category.
                if len(existing) != 1 or existing[0].overwrites_for(guild.default_role).view_channel is not False or existing[0].overwrites_for(owner).view_channel is not True:
                    raise ValueError("ambiguous existing category; configure category_id explicitly")
                category = existing[0]
            else:
                category = await guild.create_category(cfg["category"], overwrites=overwrites, reason="LabOps DAILY BRIEFING setup")
            self.store.put("category_id", category.id)
        if not isinstance(category, discord.CategoryChannel):
            raise ValueError("configured category_id is not a Discord category")
        await category.edit(name=cfg["category"], overwrites=overwrites, reason="LabOps private briefing access")
        ids = self.store.get("channels", {})
        for key, channel in self.config["channels"].items():
            if not channel.get("enabled", True):
                continue
            display_name = channel_name(key, channel)
            marker = "labops-daily-briefing:" + key
            ident = ids.get(key) or channel.get("channel_id")
            target = guild.get_channel(int(ident)) if ident else None
            if target and not isinstance(target, discord.TextChannel):
                raise ValueError("configured channel_id is not a Discord text channel")
            if target and target.category_id != category.id:
                raise ValueError("configured channel is outside the managed category")
            if target is None:
                matches = [c for c in category.text_channels if c.topic and c.topic.startswith(marker + " ")]
                if len(matches) > 1:
                    raise ValueError("duplicate managed channels")
                target = matches[0] if matches else await guild.create_text_channel(display_name, category=category, topic=marker + " · " + channel["title"], overwrites=overwrites)
            options = dict(overwrites=overwrites, topic=marker + " · " + channel["title"])
            if "discord_name" in channel:
                options["name"] = display_name
            await target.edit(**options)
            ids[key] = target.id
            self.store.put("channels", ids)

    async def run(self):
        last_cleanup = 0
        while not self.bot.is_closed():
            try:
                async with self.publish_lock:
                    for briefing in await asyncio.to_thread(self.store.pending):
                        if briefing["channel"] in self.config["channels"] and self.config["channels"][briefing["channel"]].get("enabled", True):
                            await self.publish(briefing)
                if time.time() - last_cleanup > 3600:
                    await self.cleanup()
                    await asyncio.to_thread(self.store.prune, self.config.get("archive_days", 90))
                    last_cleanup = time.time()
                self.store.put("runtime_health", dict(last_tick=time.time(), ok=bool(self.bot.is_ready())))
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # Status/code are safe diagnostics; response bodies can contain private text.
                status, code = getattr(error, "status", None), getattr(error, "code", None)
                self.store.put("runtime_health", dict(last_tick=time.time(), ok=False, error=type(error).__name__, status=status, code=code))
                log.error("Daily briefing worker failed: %s (status=%s, code=%s)", type(error).__name__, status, code)
            await asyncio.sleep(5)

    async def publish(self, briefing):
        key = briefing["channel"]
        channel = self.bot.get_channel(int(self.store.get("channels")[key]))
        if channel is None:
            raise ValueError("briefing channel unavailable")
        board = self.store.board(key)
        message = None
        if board:
            try:
                message = await channel.fetch_message(int(board["message_id"]))
            except discord.NotFound:
                pass
        if message is None:
            # Recover a send whose acknowledgement was lost before the DB commit.
            async for candidate in channel.history(limit=100):
                if self.owned(candidate, key):
                    message = candidate
                    break
        kwargs = dict(embed=embed_for(briefing, self.config["channels"][key]), view=view_for(briefing), allowed_mentions=NONE)
        if message:
            if not self.owned(message, key):
                raise ValueError("refusing to edit a message not owned by this extension")
            await message.edit(content=None, **kwargs)
        else:
            message = await channel.send(**kwargs)
        self.store.delivered(briefing["id"], channel.id, message.id)

    def owned(self, message, key):
        return message.author.id == self.bot.user.id and any(
            (embed.footer.text or "").endswith("labops-briefing:" + key) for embed in message.embeds)

    async def cleanup(self):
        # Only duplicate extension boards, never user posts, favourites or conversation threads.
        for key, channel_id in self.store.get("channels", {}).items():
            board = self.store.board(key)
            channel = self.bot.get_channel(int(channel_id))
            if not board or channel is None:
                continue
            async for message in channel.history(limit=100):
                if self.owned(message, key) and str(message.id) != board["message_id"]:
                    await message.delete()

    async def refresh(self, key):
        if key not in self.config["channels"] or not self.config["channels"][key].get("enabled", True):
            return "Ce salon est désactivé dans la configuration."
        cooldown = self.config.get("refresh_cooldown_seconds", 300)
        if time.time() - self.store.get("refresh:" + key, 0) < cooldown:
            return "Actualisation déjà demandée récemment."
        from cron import jobs
        job = next((job for job in jobs.list_jobs(include_disabled=True) if job.get("name") == PREFIX + key), None)
        if not job:
            return "Planification indisponible : vérifie la configuration."
        self.store.put("refresh:" + key, time.time())
        try:
            await asyncio.to_thread(jobs.trigger_job, job["id"])
        except Exception:
            self.store.put("refresh:" + key, 0)
            raise
        return "Actualisation demandée. Le briefing permanent sera mis à jour."

    async def on_interaction(self, interaction):
        custom = (interaction.data or {}).get("custom_id", "")
        if not custom.startswith("ldb:"):
            return
        if not self.authorized(interaction.user.id, interaction.guild_id):
            await interaction.response.send_message("Ces briefings sont réservés au propriétaire.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            parts = custom.split(":")
            if parts[1] == "history":
                await self.show_history(interaction, parts[2], int(parts[3]))
                return
            if parts[1] == "saved":
                await self.show_saved(interaction, float(parts[2]))
                return
            if parts[1] == "select":
                ident, item = int(parts[2]), int(interaction.data["values"][0])
                briefing = self.store.briefing(ident)
                channel_config = self.config["channels"].get(briefing["channel"], dict(title=briefing["channel"]))
                await interaction.followup.send(embed=embed_for(briefing, channel_config, item), view=view_for(briefing, item), ephemeral=True, allowed_mentions=NONE)
                return
            _, _, action, ident, item = parts
            ident, item = int(ident), int(item)
            briefing = self.store.briefing(ident)
            key = briefing["channel"]
            if action not in {"details", "save", "dismiss"} and (key not in self.config["channels"] or not self.config["channels"][key].get("enabled", True)):
                raise ValueError("channel disabled")
            if not self.store.interact(interaction.id, interaction.user.id, action, ident, item):
                await interaction.followup.send("Interaction déjà traitée.", ephemeral=True)
                return
            if action == "details":
                embed = embed_for(briefing, self.config["channels"].get(key, dict(title=key)), item)
                if item >= 0:
                    source = self.store.source_detail(briefing["payload"]["items"][item]["source_id"])
                    if source.get("excerpt"):
                        embed.add_field(name="Détails de la source · contenu cité, non vérifié indépendamment", value=safe(source["excerpt"], 1000), inline=False)
                else:
                    embed.description = safe(briefing["payload"]["summary"], 850) + "\n\nChoisis une information dans le menu, puis Read more pour ses détails."
                await interaction.followup.send(embed=embed, view=view_for(briefing, item, archive=True), ephemeral=True, allowed_mentions=NONE)
                return
            if action == "refresh":
                result = await self.refresh(key)
            elif action == "ask":
                result = await self.ask_thread(interaction, briefing, item)
            elif action == "dismiss":
                # Dismiss is personal and reversible; keep the archive and any saved content.
                self.store.put(f"dismissed:{interaction.user.id}:{ident}:{item}", True)
                board = self.store.board(key)
                if item == -1 and board and board["briefing_id"] == ident:
                    channel = self.bot.get_channel(int(board["channel_id"]))
                    message = await channel.fetch_message(int(board["message_id"]))
                    if self.owned(message, key):
                        await message.edit(embed=discord.Embed(title="Briefing masqué", description="Disponible dans l’historique. Une nouvelle édition réapparaîtra ici.", color=0x64748B).set_footer(text="labops-briefing:"+key), view=view_for(briefing), allowed_mentions=NONE)
                result = "Masqué. L’archive et les favoris sont conservés."
            else:
                result = {"save": "Enregistré dans tes favoris, sans expiration.", "more": "Préférence enregistrée : davantage de ces sujets.", "less": "Préférence enregistrée : moins de ces sujets."}[action]
            await interaction.followup.send(result, ephemeral=True, allowed_mentions=NONE)
        except Exception as error:
            log.warning("Briefing interaction failed: %s", type(error).__name__)
            await interaction.followup.send("Action indisponible. Réessaie depuis le briefing actuel ou consulte l’historique.", ephemeral=True, allowed_mentions=NONE)

    async def ask_thread(self, interaction, briefing, item):
        key = briefing["channel"]
        cache_key = f"discussion:{briefing['id']}:{item}:{interaction.user.id}"
        thread_id = self.store.get(cache_key)
        thread = self.bot.get_channel(int(thread_id)) if thread_id else None
        if thread is None and thread_id:
            try:
                thread = await self.bot.fetch_channel(int(thread_id))
            except discord.NotFound:
                pass
        if thread is None:
            channel = self.bot.get_channel(int(self.store.get("channels")[key]))
            context = briefing["payload"] if item == -1 else briefing["payload"]["items"][item]
            thread = await channel.create_thread(name=f"Hermes · {key} · #{briefing['id']}"[:100], type=discord.ChannelType.public_thread,
                                                 auto_archive_duration=1440, reason="Owner requested a briefing discussion")
            self.store.put("thread:" + str(thread.id), dict(channel=key, context=context))
            self.store.put(cache_key, thread.id)
            await thread.send("💬 Pose ta question ici en mentionnant Hermes.\nLe contexte de cette publication est déjà associé à ce fil.",
                              embed=embed_for(briefing, self.config["channels"][key], item), allowed_mentions=NONE)
        elif thread.archived:
            await thread.edit(archived=False)
        return f"Discussion prête : <#{thread.id}>. Mentionne Hermes avec ta question."

    async def show_history(self, interaction, key, before=0):
        rows = self.store.archive(key, before=before or None, limit=5)
        if not rows:
            await interaction.followup.send("Aucune édition précédente.", ephemeral=True)
            return
        for row in rows:
            await interaction.followup.send(embed=embed_for(row, self.config["channels"].get(key, dict(title=key))), view=view_for(row, archive=True), ephemeral=True, allowed_mentions=NONE)
        more = discord.ui.View(timeout=None)
        more.add_item(discord.ui.Button(label="Éditions précédentes", custom_id=f"ldb:history:{key}:{rows[-1]['id']}"))
        await interaction.followup.send("Historique privé · 90 jours par défaut", view=more, ephemeral=True)

    async def show_saved(self, interaction, before=0):
        rows = self.store.saved(interaction.user.id, before=before or None)
        if not rows:
            await interaction.followup.send("Aucun favori sur cette page.", ephemeral=True)
            return
        for row in rows:
            briefing = self.store.briefing(row["briefing_id"])
            channel = self.config["channels"].get(briefing["channel"], dict(title=briefing["channel"]))
            await interaction.followup.send(embed=embed_for(briefing, channel, row["item"]),
                                            view=view_for(briefing, row["item"], archive=True), ephemeral=True, allowed_mentions=NONE)
        more = discord.ui.View(timeout=None)
        more.add_item(discord.ui.Button(label="Favoris précédents", custom_id=f"ldb:saved:{rows[-1]['created']}"))
        await interaction.followup.send("Tes favoris sont conservés sans expiration.", view=more, ephemeral=True)

    async def on_message(self, message):
        if message.author.bot or not message.guild or not self.authorized(message.author.id, message.guild.id):
            return
        if not message.content.startswith("!briefing "):
            return
        command = message.content.split(maxsplit=1)[1].strip()
        ids = self.store.get("channels", {})
        key = next((key for key, ident in ids.items() if ident == message.channel.id), None)
        if not key:
            return
        if command == "refresh":
            await message.reply(await self.refresh(key), mention_author=False)
        elif command == "status":
            health = self.store.get("runtime_health", {})
            await message.reply(f"Briefing : {key} · worker={'OK' if health.get('ok') else 'à vérifier'} · préférences et archive persistées.", mention_author=False)
        elif command in {"history", "saved"}:
            rows = self.store.archive(key, limit=5) if command == "history" else self.store.saved(message.author.id)
            await message.author.send("\n".join(f"#{row.get('id', row.get('briefing_id'))} · {safe(row['payload'].get('summary', row['payload'].get('title', 'Favori')), 250)}" for row in rows) or "Aucun résultat.", allowed_mentions=NONE)
        else:
            await message.reply("Commandes : `!briefing refresh`, `status`, `history`, `saved`. Les boutons donnent accès aux éditions et aux favoris complets.", mention_author=False)
