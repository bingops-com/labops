"""Private music board on the existing Discord bot; no model-facing music data."""
import asyncio
import logging
import os
import re
import time
from datetime import date
import discord
from .discord_ui import MONTHS,safe
from .spotify_client import SpotifyError
from .spotify_music import Discovery,reconcile

log=logging.getLogger(__name__)
MARKER='labops-music:daily'
SPOTIFY_GREEN=0x1DB954


def release_date(value):
    """Respect Spotify's year/month/day precision; never invent a release day."""
    value=str(value or '')
    try:
        if re.fullmatch(r'\d{4}',value):return str(date(int(value),1,1).year)
        if re.fullmatch(r'\d{4}-\d{2}',value):
            day=date.fromisoformat(value+'-01')
            return f'{MONTHS[day.month]} {day.year}'
        day=date.fromisoformat(value)
        return f'{day.day} {MONTHS[day.month]} {day.year}'
    except ValueError:return ''


def is_music_board(message):
    # New cards keep the recovery identity in their persistent select, rather
    # than exposing an internal marker in the footer. Recognize old cards too.
    return (any(e.footer.text and e.footer.text.endswith(MARKER) for e in message.embeds)
            or any(re.fullmatch(r'lm:track:[1-9]\d*',str(getattr(child,'custom_id','')))
                   for row in message.components for child in getattr(row,'children',[])))


def listing(tracks):
    return '\n\n'.join(f"**{i+1}. [{safe(t['title'],65)}]({t['url']})**\n{safe(t['artist'],65)}" for i,t in enumerate(tracks))


def card(edition):
    tracks=edition['tracks']
    embed=discord.Embed(title='🎧 Ta sélection musicale',
        description=f"{len(tracks)} titres sélectionnés hors de tes playlists.",color=SPOTIFY_GREEN)
    for i,track in enumerate(tracks):
        released=release_date(track.get('date'))
        link=f"[Écouter sur Spotify]({track['url']})"
        embed.add_field(name=f"{i+1:02d}  {safe(track['title'],120)}",
            value=safe(track['artist'],180)+'\n'+link+(f' · {released}' if released else ''),inline=False)
    embed.set_footer(text=f"Sélection du {release_date(edition['day'])} · Spotify")
    view=discord.ui.View(timeout=None)
    options=[discord.SelectOption(label=f"{i+1:02d} · {t['title']}"[:100],description=t['artist'][:100] or 'Spotify',value=str(i)) for i,t in enumerate(tracks)]
    view.add_item(discord.ui.Select(placeholder='Un titre à garder ? Choisis-le ici',options=options,custom_id=f"lm:track:{edition['id']}",row=0))
    for action,label,emoji in [('refresh','Autres titres','🔄'),('history','Historique','🗓️'),('favorites','Mes favoris','🔖')]:
        view.add_item(discord.ui.Button(label=label,emoji=emoji,custom_id='lm:'+action,style=discord.ButtonStyle.secondary,row=1))
    return embed,view


class Runtime:
    def __init__(self,bot,config,store):
        self.bot,self.config,self.store=bot,config,store
        self.music=Discovery(os.environ.get('HERMES_HOME','/opt/data'),config)
        self.task=None;self.refresh_lock=asyncio.Lock()
        self.channel=None

    async def on_ready(self):
        if not self.task or self.task.done():self.task=asyncio.create_task(self.run(),name='labops-music-outbox')

    async def ensure_channel(self):
        cfg=self.config['discord'];guild=self.bot.get_guild(int(cfg['guild_id']))
        if not guild:raise ValueError('configured guild unavailable')
        ident=self.store.get('categories',{}).get('default')
        category=guild.get_channel(int(ident)) if ident else None
        if category is None:raise ValueError('daily briefing category not ready')
        owner=guild.get_member(int(cfg['owner_id'])) or await guild.fetch_member(int(cfg['owner_id']))
        overwrites={guild.default_role:discord.PermissionOverwrite(view_channel=False),
            owner:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True),
            guild.me:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,embed_links=True,manage_channels=True)}
        matches=[c for c in category.text_channels if c.topic and c.topic.startswith(MARKER+' ')]
        channel_id=self.music.state.get('channel')
        target=guild.get_channel(int(channel_id)) if channel_id else None
        if target and (not isinstance(target,discord.TextChannel) or target.category_id!=category.id):raise ValueError('music channel outside managed category')
        if not target:
            if len(matches)>1:raise ValueError('duplicate music channels')
            target=matches[0] if matches else await guild.create_text_channel(self.config['music_briefing']['discord_name'],category=category,
                topic=MARKER+' · Cinq titres chaque matin · sorties des artistes de tes playlists',overwrites=overwrites)
        await target.edit(name=self.config['music_briefing']['discord_name'],overwrites=overwrites)
        self.music.state.put('channel',str(target.id));self.channel=target

    async def publish(self,edition):
        embed,view=card(edition);message=None
        ident=self.music.state.get('message')
        if ident:
            try:message=await self.channel.fetch_message(int(ident))
            except discord.NotFound:pass
        if message and message.author.id!=self.bot.user.id:raise ValueError('foreign music message')
        if not message:
            async for candidate in self.channel.history(limit=50):
                if candidate.author.id==self.bot.user.id and is_music_board(candidate):
                    message=candidate;break
        if message:await message.edit(embed=embed,view=view,allowed_mentions=discord.AllowedMentions.none())
        else:message=await self.channel.send(embed=embed,view=view,allowed_mentions=discord.AllowedMentions.none())
        self.music.state.put('message',str(message.id))
        with self.music.state.db() as db:db.execute('UPDATE editions SET delivered=1 WHERE id<=?',(edition['id'],))

    async def run(self):
        while not self.bot.is_closed():
            try:
                from cron import jobs
                await asyncio.to_thread(reconcile,self.config,jobs)
                if not self.config['music_briefing']['enabled']:
                    self.store.put('music_health',dict(ok=True,enabled=False,last_tick=time.time()));return
                await self.ensure_channel()
                repaint=True
                while not self.bot.is_closed():
                    latest=self.music.state.latest()
                    if latest and (not latest['delivered'] or repaint):await self.publish(latest)
                    repaint=False
                    self.store.put('music_health',dict(ok=True,enabled=True,last_tick=time.time(),
                        edition=latest['id'] if latest else None,count=len(latest['tracks']) if latest else 0))
                    await asyncio.sleep(5)
            except asyncio.CancelledError:raise
            except Exception as error:
                self.store.put('music_health',dict(ok=False,error=type(error).__name__,last_tick=time.time()))
                log.warning('Music outbox unavailable: %s',type(error).__name__)
                await asyncio.sleep(30)

    async def on_interaction(self,interaction):
        ident=(interaction.data or {}).get('custom_id','')
        if not ident.startswith('lm:'):return
        cfg=self.config['discord']
        if str(interaction.user.id)!=str(cfg['owner_id']) or str(interaction.guild_id)!=str(cfg['guild_id']):
            await interaction.response.send_message('Cette sélection est personnelle.',ephemeral=True);return
        await interaction.response.defer(ephemeral=True,thinking=True)
        try:
            parts=ident.split(':');action=parts[1]
            if action=='refresh':
                async with self.refresh_lock:
                    if time.time()-self.music.state.get('last_refresh',0)<300:
                        await interaction.followup.send('Une actualisation vient déjà d’être demandée. Réessaie dans cinq minutes.',ephemeral=True);return
                    self.music.state.put('last_refresh',time.time())
                    await asyncio.to_thread(self.music.prepare,refresh=True)
                await interaction.followup.send('Cinq autres titres sont prêts ; la carte va être actualisée.',ephemeral=True)
            elif action=='favorites':
                tracks=self.music.state.favorites()
                await interaction.followup.send(embed=discord.Embed(title='Tes titres enregistrés',description=listing(tracks) if tracks else 'Aucun titre enregistré.',color=0x1DB954),ephemeral=True)
            elif action=='history':
                editions=self.music.state.history()
                if not editions:await interaction.followup.send('Pas encore d’historique.',ephemeral=True);return
                view=discord.ui.View(timeout=300)
                view.add_item(discord.ui.Select(custom_id='lm:history-pick',placeholder='Choisir une édition',
                    options=[discord.SelectOption(label=f"{e['day']} · édition {e['id']}",value=str(e['id'])) for e in editions]))
                await interaction.followup.send('Les sept dernières éditions :',view=view,ephemeral=True)
            elif action=='history-pick':
                edition_id=int(interaction.data['values'][0])
                edition=next(e for e in self.music.state.history() if e['id']==edition_id)
                embed,view=card(edition)
                await interaction.followup.send(embed=embed,view=view,ephemeral=True)
            elif action=='track':
                edition_id=int(parts[2]);index=int(interaction.data['values'][0])
                with self.music.state.db() as db:row=db.execute('SELECT payload FROM editions WHERE id=?',(edition_id,)).fetchone()
                import json
                if not row or index<0:raise ValueError('unknown track')
                track=json.loads(row[0])[index]
                embed=discord.Embed(title=track['title'][:256],description=safe(track['artist'],180),url=track['url'],color=0x1DB954)
                released=release_date(track.get('date'))
                embed.set_footer(text='Spotify'+(' · Sortie : '+released if released else ''))
                view=discord.ui.View(timeout=300)
                view.add_item(discord.ui.Button(label='Écouter sur Spotify',url=track['url']))
                for vote,label in [('save','Enregistrer'),('more','Plus de cet artiste'),('less','Moins de cet artiste')]:
                    view.add_item(discord.ui.Button(label=label,custom_id=f'lm:{vote}:{edition_id}:{index}'))
                await interaction.followup.send(embed=embed,view=view,ephemeral=True)
            elif action in {'save','more','less'}:
                self.music.state.vote(int(parts[2]),int(parts[3]),action)
                await interaction.followup.send('Titre enregistré dans tes favoris Hubertnetes.' if action=='save' else 'Préférence enregistrée pour les prochaines sélections.',ephemeral=True)
            else:await interaction.followup.send('Action inconnue.',ephemeral=True)
        except SpotifyError as error:
            await interaction.followup.send('Sélection temporairement indisponible ('+error.code+'). La dernière édition est conservée.',ephemeral=True)
        except Exception as error:
            log.warning('Music interaction unavailable: %s',type(error).__name__)
            await interaction.followup.send('Action indisponible ; la dernière édition est conservée.',ephemeral=True)


def register(ctx,config,store):
    def wire_music_briefing(bot,adapter):
        runtime=Runtime(bot,config,store)
        bot.add_listener(runtime.on_ready,'on_ready');bot.add_listener(runtime.on_interaction,'on_interaction')
        if bot.is_ready():asyncio.create_task(runtime.on_ready(),name='music-briefing-ready')
    ctx.register_platform_handler('discord',wire_music_briefing)
