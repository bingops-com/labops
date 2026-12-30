"""Discord presentation and interactions attached to Hermes' existing Bot."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import discord

from .core import ACTIONS, PREFIX, category_names, channel_name, reconcile_jobs

log = logging.getLogger(__name__)
LABELS = dict(zip(ACTIONS, ("Détails", "Enregistrer", "Ignorer", "Plus", "Moins", "Actualiser", "Discuter")))
# Discord rejects text-only Unicode symbols such as ✕ and ↻ as button emoji.
ICONS = dict(zip(ACTIONS, ("🔎", "🔖", "❌", "👍", "👎", "🔄", "💬")))
NONE = discord.AllowedMentions.none()
SIGNATURES = {"weather": "météo", "devops-news": "veille DevOps", "ai-news": "veille IA",
              "labops-status": "LabOps", "software-updates": "versions", "singapore-jobs": "Singapour",
              "cka-training": "pratique CKA", "tech-discovery": "découvertes", "saas-ideas": "apps perso", "trends": "tendances"}
MONTHS = ("", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
DAYS = ("Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim.")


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


def clipped(value, limit):
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value if len(value) <= limit else value[:limit-1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def safe(value, limit):
    return clipped(discord.utils.escape_mentions(discord.utils.escape_markdown(str(value))), limit)


def signature(key):
    return "Hubertnetes · " + SIGNATURES.get(key, key.replace("-", " "))


def source_facts(entry, store):
    if not store:
        return {}
    try:
        facts = json.loads(store.source_detail(entry["source_id"]).get("excerpt", "{}"))
        return facts if isinstance(facts, dict) else {}
    except (ValueError, TypeError):
        return {}


def update_badge(entry, store):
    from .update_catalog import CATALOG,eligibility
    facts=source_facts(entry,store)
    status=facts.get('eligibility')
    if not status and store:
        # Repaint an older edition accurately before its next scheduled refresh.
        try:
            source=store.source_detail(entry['source_id'])
            parts=urlsplit(entry['url']).path.strip('/').split('/')
            repo='/'.join(parts[:2]);tag=parts[-1]
            known=next((v for v in CATALOG.values() if v[0].lower()==repo.lower()),None)
            match=re.search(r'Version déclarée dans LabOps: (\S+)\. ',source.get('excerpt',''))
            if known and match and tag.startswith(known[1]) and match[1].startswith(known[1]):
                status=eligibility(match[1][len(known[1]):],tag[len(known[1]):])
        except (ValueError,KeyError):pass
    return dict(eligible='🟢 Patch/mineure à valider',major_review='🟠 Revue majeure requise',
                already_declared='Déjà déclarée dans Git',outdated_proposal='Proposition dépassée',
                unsupported_version='Procédure dédiée',dedicated_procedure='Procédure dédiée').get(status,'Versions à revérifier dans la sélection')


def number(value):
    return f"{value:g}".replace(".", ",") if isinstance(value, (float, int)) else "—"


def weather_sky(code, is_day=1):
    if code == 0: return ("☀️", "Ciel dégagé") if is_day else ("🌙", "Ciel dégagé")
    if code == 1: return ("🌤️", "Peu nuageux") if is_day else ("🌙", "Peu nuageux")
    if code == 2: return ("⛅", "Éclaircies") if is_day else ("☁️", "Nuages épars")
    if code == 3: return "☁️", "Couvert"
    if code in {45, 48}: return "🌫️", "Brouillard"
    if code in {51, 53, 55}: return "🌦️", "Bruine"
    if code in {56, 57, 66, 67}: return "🌧️", "Pluie verglaçante"
    if code in {61, 63, 65}: return "🌧️", "Pluie"
    if code in {71, 73, 75, 77, 85, 86}: return "🌨️", "Neige"
    if code in {80, 81, 82}: return "🌦️", "Averses"
    if code in {95, 96, 99}: return "⛈️", "Orage"
    return "", "Prévisions"


def degrees(value):
    return f"{value:.0f}°" if isinstance(value, (int, float)) else "—"


def weather_card(embed, items, store):
    facts = [source_facts(entry, store) for entry in items]
    if not facts or not all("temperature_2m_max" in day and "time" in day for day in facts):
        return False
    facts.sort(key=lambda day: day["time"])
    today = facts[0]
    current = today.get("current", {})
    icon, sky = weather_sky(current.get("weather_code", today.get("weather_code")), current.get("is_day", 1))
    if isinstance(current.get("temperature_2m"), (int, float)):
        embed.title = f"Antibes · {degrees(current['temperature_2m'])}"
    else:
        embed.title = "Antibes · prévisions"
    high_low = f"↑ {degrees(today.get('temperature_2m_max'))}  ↓ {degrees(today.get('temperature_2m_min'))}"
    feels = f"Ressenti {degrees(current['apparent_temperature'])} · " if isinstance(current.get("apparent_temperature"), (int, float)) else ""
    wind_label = "Vent" if "wind_speed_10m" in current else "Vent max."
    wind = current.get("wind_speed_10m", today.get("wind_speed_10m_max"))
    embed.description = (f"{icon} **{sky}**\n{feels}{high_low}\n"
                         f"Pluie {number(today.get('precipitation_probability_max'))} % · {wind_label} {number(wind)} km/h")
    hours = today.get("hourly", [])[:4]
    if hours:
        embed.add_field(name="Prochaines heures", value=" · ".join(
            f"{datetime.fromisoformat(hour['time']):%H} h {weather_sky(hour.get('weather_code'), hour.get('is_day', 1))[0]} **{degrees(hour.get('temperature_2m'))}**"
            for hour in hours), inline=False)
    if len(facts) > 1:
        embed.add_field(name="À venir", value="\n".join(
            f"{DAYS[datetime.fromisoformat(day['time']).weekday()]} {weather_sky(day.get('weather_code'))[0]}  "
            f"{degrees(day.get('temperature_2m_min'))} — **{degrees(day.get('temperature_2m_max'))}** · {number(day.get('precipitation_probability_max'))} %"
            for day in facts[1:4]), inline=False)
    embed.url = items[0]["url"]
    # The source snapshot time, never the time this persistent message is repainted.
    stamp = datetime.fromisoformat(today.get("collected_at", today["time"]))
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(ZoneInfo("Europe/Paris"))
    label = stamp.strftime("%d/%m %H:%M") if today.get("collected_at") else stamp.strftime("%d/%m")
    embed.set_footer(text=f"Open-Meteo · {label} Paris · {signature('weather')}")
    return True


def infrastructure_card(embed, items, store):
    facts = source_facts(items[0], store) if items else {}
    if facts.get("format") != "labops-observation-v2":
        return False
    apps, pods, events = facts["applications"], facts["pods"], facts["events"]
    embed.description = "Observation en lecture seule · aucune action automatique."
    for label, value in (("Applications", f"**{apps['healthy']} / {apps['total']}** saines"),
                         ("Pods actifs", f"**{pods['phases'].get('Running', 0)}** Running"),
                         ("Warnings", f"**{events['total']}** événements récents")):
        embed.add_field(name=label, value=value, inline=True)
    if apps["attention"]:
        embed.color = discord.Color(0xD5A452)
        embed.add_field(name="À examiner", value="\n".join(f"• **{safe(a['name'], 60)}** · {safe(a['health'], 30)} / {safe(a['sync'], 30)}" for a in apps["attention"][:4]), inline=False)
    elif apps["healthy"] == apps["total"] and apps["total"]:
        embed.color = discord.Color(0x59BCA0)
        embed.add_field(name="Argo CD", value="Toutes les applications sont synchronisées et saines.", inline=False)
    incidents = facts.get('incidents', {})
    if incidents.get('available'):
        value = f"**{incidents['groups']} incident(s) · {incidents['alerts']} alerte(s)** dans les derniers états reçus."
        if incidents['groups']:
            embed.color = discord.Color(0xD5A452)
            value += '\n'+'\n'.join('• '+safe(i['alertname'],80)+' · '+safe(i.get('namespace') or 'cluster',60) for i in incidents['items'][:4])
        if incidents.get('oldest_receipt_age_seconds',0)>46800:
            value += '\n⚠ Au moins une confirmation source a plus de 13 h.'
        embed.add_field(name='Alertes suivies par Hermes', value=value, inline=False)
    else:
        embed.add_field(name='Alertes', value='Suivi indisponible pour ce relevé · ne pas interpréter Argo Healthy comme une absence d’incident.', inline=False)
    failed = pods['phases'].get('Failed', 0)
    if failed:
        embed.add_field(name="À vérifier", value=f"{failed} Pods Failed conservés dans l’inventaire. Un Pod de Job terminé en échec ne prouve pas un incident encore actif.", inline=False)
    embed.add_field(name="Synthèse", value=safe(items[0]["summary"], 240), inline=False)
    return True


def embed_for(briefing, channel, item=-1, *, store=None):
    payload = briefing["payload"]
    stamp = datetime.fromtimestamp(briefing["created"], ZoneInfo("Europe/Paris"))
    if item >= 0:
        entry = payload["items"][item]
        embed = discord.Embed(title=clipped(entry["title"], 180), description=safe(entry["summary"], 650), url=entry["url"], color=channel.get("color", 0x7890AE))
        if entry.get("why"):
            embed.add_field(name="Pour toi", value=safe(entry["why"], 250), inline=False)
        embed.add_field(name="Source", value=f"[{urlsplit(entry['url']).hostname}]({entry['url']})", inline=False)
    else:
        embed = discord.Embed(title=clipped(channel.get("heading", channel["title"]), 100), description=safe(payload["summary"].split("\n⚠")[0], 120), color=channel.get("color", 0x7890AE))
        items = payload["items"]
        if channel.get('layout')=='ideas':
            for i,entry in enumerate(items):
                embed.add_field(name=f"{i+1:02}  {clipped(entry['title'],85)}",value=(safe(entry['summary'],220)+'\n'+
                    safe(entry.get('why',''),180)+'\n'+f"[Inspiration]({entry['url']})"),inline=False)
        if channel.get('layout')=='updates':
            for entry in items:
                embed.add_field(name=clipped(entry['title'],85),value=update_badge(entry,store)+'\n'+safe(entry['summary'],220)+'\n'+f"[Notes de version]({entry['url']})",inline=False)
        if channel.get('layout') == 'trends':
            for topic, icon in [('IA', '🧠'), ('DevOps', '⚙️'), ('Crypto', '🔐')]:
                entry = next((e for e in items if e.get('topic') == topic), None)
                if entry:
                    from .trends import KINDS
                    texts=[('',entry['summary'],220),('\n**Pourquoi ça compte** · ',entry.get('why',''),180)]
                    if entry.get('action'):texts.append(('\n**À faire** · ',entry['action'],180))
                    signal=''
                    if entry.get('retained_from'):
                        verified=datetime.fromtimestamp(entry['retained_from'],ZoneInfo('Europe/Paris'))
                        signal=f"\n**Dernière sélection vérifiée** · {verified.day} {MONTHS[verified.month]} {verified:%H:%M} Paris"
                    measured=[(metric,data) for metric,data in entry.get('radar',{}).items()
                              if isinstance(data,dict) and data.get('status')=='measured']
                    if measured:
                        metric,data=measured[0]
                        unit=dict(stars='étoiles GitHub',points='points HN',comments='commentaires HN').get(metric,metric)
                        signal=f"\n**Signal observé** · {number(data['delta'])} {unit} en {number(data['hours'])} h"
                        if data.get('accelerating'):signal+=' · accélération mesurée'
                    links=f"\n[Source]({entry['url']})"
                    if entry.get('discussion_url'):
                        links += f" · [Discussion HN]({entry['discussion_url']})"
                    value=''.join(prefix+safe(text,limit) for prefix,text,limit in texts)+signal+links
                    if len(value)>1024:
                        budget=(1024-len(signal+links)-sum(len(prefix) for prefix,_,_ in texts))//len(texts)
                        value=''.join(prefix+safe(text,max(1,min(limit,budget))) for prefix,text,limit in texts)+signal+links
                    kind='Suivi' if entry.get('retained_from') else KINDS.get(entry.get('kind','news'),'Actualité')
                    embed.add_field(name=f"{icon} {topic} · {kind} · {clipped(entry['title'], 85)}", value=value, inline=False)
                else:
                    errors = store.get('source-errors:'+payload['channel'], []) if store else []
                    incomplete = any(e['source'].startswith(topic+' · ') for e in errors)
                    embed.add_field(name=f"{icon} {topic}", value='Veille incomplète · aucun événement suffisamment vérifié retenu.' if incomplete else 'Pas d’événement majeur retenu aujourd’hui.', inline=False)
        specialized = (channel.get('layout') in {'ideas', 'trends', 'updates'} or (channel.get("layout") == "weather" and weather_card(embed, items, store)) or
                       (channel.get("layout") == "infrastructure" and infrastructure_card(embed, items, store)))
        if not specialized:
            for i, entry in enumerate(items[:3]):
                embed.add_field(name=f"{i+1:02}  {clipped(entry['title'], 85)}",
                                value=f"{safe(entry['summary'], 450 if channel.get('layout') == 'exercise' else 120)}\n[{urlsplit(entry['url']).hostname}]({entry['url']})", inline=False)
            if len(items) > 3:
                embed.add_field(name=f"+ {len(items)-3} infos à explorer", value="Tous les sujets et leurs détails sont dans le menu ci-dessous.", inline=False)
        if not items and channel.get('layout') != 'trends':
            embed.add_field(name=channel.get("empty_title", "Rien de nouveau pour le moment"),
                            value=channel.get("empty_message", "Les contenus précédents restent dans l’historique."), inline=False)
        if "\n⚠" in payload["summary"]:
            embed.add_field(name="Collecte partielle", value=safe(payload["summary"].split("\n⚠", 1)[1], 350), inline=False)
    if not embed.footer.text:
        embed.set_footer(text=f"{stamp.day:02} {MONTHS[stamp.month]} · {stamp:%H:%M} Paris  /  {signature(payload['channel'])}")
    return embed


def view_for(briefing, item=-1, *, archive=False):
    view = discord.ui.View(timeout=None)
    if item == -1 and briefing["payload"]["items"]:
        options = [discord.SelectOption(label=clipped(entry["title"], 100), value=str(i),
                                        description="Lire · enregistrer · affiner · discuter") for i, entry in enumerate(briefing["payload"]["items"])]
        view.add_item(discord.ui.Select(placeholder="Une info t’intéresse ? Choisis-la ici", options=options,
                                       custom_id=f"ldb:select:{briefing['id']}", row=0))
    actions = ("ask", "refresh") if item == -1 else ("details", "save", "ask", "more", "less", "dismiss", "refresh")
    for i, action in enumerate(actions):
        row = 1 if item == -1 else (0 if i < 3 else 1)
        view.add_item(discord.ui.Button(label=LABELS[action], emoji=ICONS[action] if item >= 0 else None,
                                       style=discord.ButtonStyle.primary if action == "ask" else discord.ButtonStyle.secondary,
                                       custom_id=f"ldb:a:{action}:{briefing['id']}:{item}", row=row))
    if item == -1 and not archive:
        key = briefing["channel"]
        view.add_item(discord.ui.Button(label="Historique", custom_id=f"ldb:history:{key}:0", row=1))
        view.add_item(discord.ui.Button(label="Favoris", custom_id="ldb:saved:0", row=1))
    if item == -1 and not archive and briefing['channel']=='software-updates':
        view.add_item(discord.ui.Button(label='Mettre à jour',custom_id=f"lsu:choose:{briefing['id']}",row=1))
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
                await self.refresh_boards()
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
        category_ids = self.store.get("categories", {})
        legacy = self.store.get("category_id") or cfg.get("category_id")
        if legacy:
            category_ids.setdefault("default", legacy)
        categories = {}
        for group, name in category_names(self.config).items():
            ident = category_ids.get(group)
            category = guild.get_channel(int(ident)) if ident else None
            if category is None:
                existing = [c for c in guild.categories if c.name == name]
                if existing:
                    # Recover a create whose acknowledgement was lost, only if private.
                    if len(existing) != 1 or existing[0].overwrites_for(guild.default_role).view_channel is not False or existing[0].overwrites_for(owner).view_channel is not True:
                        raise ValueError("ambiguous existing category; configure its managed ID")
                    category = existing[0]
                else:
                    category = await guild.create_category(name, overwrites=overwrites, reason="Hubertnetes private briefing setup")
            if not isinstance(category, discord.CategoryChannel):
                raise ValueError("managed category ID is not a Discord category")
            category_ids[group] = category.id
            self.store.put("categories", category_ids)
            if group == "default":
                self.store.put("category_id", category.id)
            await category.edit(name=name, overwrites=overwrites, reason="Hubertnetes private briefing access")
            categories[group] = category
        ids = self.store.get("channels", {})
        for key, channel in self.config["channels"].items():
            if not channel.get("enabled", True):
                continue
            category = categories[channel.get("category", "default")]
            display_name = channel_name(key, channel)
            marker = "labops-daily-briefing:" + key
            ident = ids.get(key) or channel.get("channel_id")
            target = guild.get_channel(int(ident)) if ident else None
            if target and not isinstance(target, discord.TextChannel):
                raise ValueError("configured channel_id is not a Discord text channel")
            if target and target.category_id not in set(category_ids.values()):
                raise ValueError("configured channel is outside the managed categories")
            if target is None:
                matches = [c for cat in categories.values() for c in cat.text_channels if c.topic and c.topic.startswith(marker + " ")]
                if len(matches) > 1:
                    raise ValueError("duplicate managed channels")
                target = matches[0] if matches else await guild.create_text_channel(display_name, category=category, topic=marker + " · " + channel["title"], overwrites=overwrites)
            options = dict(overwrites=overwrites, topic=marker + " · " + channel["title"])
            if target.category_id != category.id:
                options["category"] = category
            if "discord_name" in channel:
                options["name"] = display_name
            await target.edit(**options)
            ids[key] = target.id
            self.store.put("channels", ids)
        await self.retire_channels(guild, set(category_ids.values()))
        await self.retire_features(guild, set(category_ids.values()))

    async def retire_channels(self, guild, category_ids):
        for key, ident in self.config['discord'].get('retired_channels', {}).items():
            try:
                target = guild.get_channel(int(ident)) or await guild.fetch_channel(int(ident))
                if (not isinstance(target, discord.TextChannel) or target.category_id not in category_ids
                        or not (target.topic or '').startswith('labops-daily-briefing:'+key+' ')):
                    raise ValueError('refusing to retire a channel outside its exact managed identity')
                await target.delete(reason='Retrait explicitement demandé par le propriétaire, déclaré dans Git')
            except discord.NotFound:
                pass

    async def retire_features(self, guild, category_ids):
        targets = []
        for feature, record in self.config['discord'].get('retired_features', {}).items():
            if self.config.get(feature, {}).get('enabled', False):
                raise ValueError('cannot retire an active feature')
            try:
                target = guild.get_channel(int(record['channel_id'])) or await guild.fetch_channel(int(record['channel_id']))
            except discord.NotFound:
                continue
            if (not isinstance(target, discord.TextChannel) or target.category_id not in category_ids
                    or str(target.category_id) != str(record['category_id'])
                    or not (target.topic or '').startswith(record['topic_prefix'])):
                raise ValueError('feature retirement target differs from its declared identity')
            targets.append(target)
        for target in targets:
            await target.delete(reason='Retrait du briefing explicitement demandé par le propriétaire, déclaré dans Git')

    async def refresh_boards(self):
        # Repaint existing messages after a presentation/config rollout, without
        # a model call, new edition, or reappearing personally dismissed board.
        owner = self.config["discord"]["owner_id"]
        for key, channel in self.config["channels"].items():
            board = self.store.board(key)
            if board and channel.get("enabled", True) and not self.store.get(f"dismissed:{owner}:{board['briefing_id']}:-1", False):
                await self.publish(self.store.briefing(board["briefing_id"]))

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
        kwargs = dict(embed=embed_for(briefing, self.config["channels"][key], store=self.store), view=view_for(briefing), allowed_mentions=NONE)
        if message:
            if not self.owned(message, key):
                raise ValueError("refusing to edit a message not owned by this extension")
            await message.edit(content=None, **kwargs)
        else:
            message = await channel.send(**kwargs)
        self.store.delivered(briefing["id"], channel.id, message.id)

    def owned(self, message, key):
        return message.author.id == self.bot.user.id and any(
            (embed.footer.text or "").endswith(("labops-briefing:" + key, signature(key),
                "Hubertnetes · " + key.replace("-", " "))) for embed in message.embeds)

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
                await interaction.followup.send(embed=embed_for(briefing, channel_config, item, store=self.store), view=view_for(briefing, item), ephemeral=True, allowed_mentions=NONE)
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
                embed = embed_for(briefing, self.config["channels"].get(key, dict(title=key)), item, store=self.store)
                if item >= 0:
                    source = self.store.source_detail(briefing["payload"]["items"][item]["source_id"])
                    if source.get("excerpt"):
                        embed.add_field(name="Détails de la source · contenu cité, non vérifié indépendamment", value=safe(source["excerpt"], 1000), inline=False)
                else:
                    embed.description = safe(briefing["payload"]["summary"], 850) + "\n\nChoisis une information dans le menu, puis Détails pour en savoir plus."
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
                              embed=embed_for(briefing, self.config["channels"][key], item, store=self.store), allowed_mentions=NONE)
        elif thread.archived:
            await thread.edit(archived=False)
        return f"Discussion prête : <#{thread.id}>. Mentionne Hermes avec ta question."

    async def show_history(self, interaction, key, before=0):
        rows = self.store.archive(key, before=before or None, limit=5)
        if not rows:
            await interaction.followup.send("Aucune édition précédente.", ephemeral=True)
            return
        for row in rows:
            await interaction.followup.send(embed=embed_for(row, self.config["channels"].get(key, dict(title=key)), store=self.store), view=view_for(row, archive=True), ephemeral=True, allowed_mentions=NONE)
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
            await interaction.followup.send(embed=embed_for(briefing, channel, row["item"], store=self.store),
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
