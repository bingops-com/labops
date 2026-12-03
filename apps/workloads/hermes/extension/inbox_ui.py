"""Owner-only text capture, task controls and durable Discord delivery."""
import asyncio
import hashlib
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
import discord
from .core import Store
from .discord_ui import safe
from .inbox import Inbox,PREFIX,PARIS,queue,reconcile,reminder_time

log=logging.getLogger(__name__)
MARKER='labops-personal-inbox'


def item_line(item):
    label='💡' if item['kind']=='idea' else '🔔' if item['remind'] else '☐'
    due=' · '+item['due'] if item['due'] else ''
    return f"{label} **#{item['id']} · {safe(item['title'],140)}**{due}"


def selection(items,custom='li:select'):
    view=discord.ui.View(timeout=None)
    if items:view.add_item(discord.ui.Select(custom_id=custom,placeholder='Choisir une tâche ou une idée',options=[
        discord.SelectOption(label=f"#{i['id']} · {i['title']}"[:100],value=str(i['id'])) for i in items[:25]]))
    return view


def board(inbox):
    items=inbox.items();today=datetime.now(PARIS).date().isoformat()
    tasks=[i for i in items if i['kind']!='idea' and (not i['due'] or i['due']<=today)]
    ideas=[i for i in items if i['kind']=='idea'];pending=inbox.pending()
    description='\n\n'.join(item_line(i) for i in tasks[:3]) or 'Aucune priorité pour aujourd’hui.'
    description+='\n\nÉcris ici une tâche, une idée ou un rappel, sans mentionner le bot.'
    embed=discord.Embed(title='🧠 Vide-tête · aujourd’hui',description=description,color=0x8B83D1)
    if pending:embed.add_field(name='À organiser ou préciser',value=f'{len(pending)} message(s) conservé(s). Utilise Relancer si le classement a échoué.',inline=False)
    embed.set_footer(text=f"{today} · {len(items)-len(ideas)} tâches · {len(ideas)} idées · {MARKER}")
    view=selection(items)
    for mode,label in [('all','Tout voir'),('ideas','Idées'),('done','Terminés')]:
        view.add_item(discord.ui.Button(label=label,custom_id='li:list:'+mode+':0',style=discord.ButtonStyle.secondary,row=1))
    view.add_item(discord.ui.Button(label='Relancer',custom_id='li:retry',style=discord.ButtonStyle.secondary,row=1))
    return embed,view


class Runtime:
    def __init__(self,bot,config,store):
        self.bot,self.config,self.store=bot,config,store
        self.inbox=Inbox(Path(os.environ.get('HERMES_HOME','/opt/data'))/'inbox/state.sqlite3')
        self.task=None;self.channel=None;self.last_digest=None

    def authorized(self,user,guild):
        cfg=self.config['discord'];return str(user)==str(cfg['owner_id']) and str(guild)==str(cfg['guild_id'])

    async def on_ready(self):
        if not self.task or self.task.done():self.task=asyncio.create_task(self.run(),name='labops-personal-inbox')

    async def ensure_channel(self):
        guild=self.bot.get_guild(int(self.config['discord']['guild_id']))
        category_id=self.store.get('categories',{}).get('default')
        category=guild.get_channel(int(category_id)) if guild and category_id else None
        if category is None:raise ValueError('personal category not ready')
        owner_id=int(self.config['discord']['owner_id']);owner=guild.get_member(owner_id) or await guild.fetch_member(owner_id)
        overwrites={guild.default_role:discord.PermissionOverwrite(view_channel=False),owner:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True),
            guild.me:discord.PermissionOverwrite(view_channel=True,send_messages=True,embed_links=True,read_message_history=True,manage_channels=True)}
        ident=self.store.get('inbox_channel');target=guild.get_channel(int(ident)) if ident else None
        if target and (not isinstance(target,discord.TextChannel) or target.category_id!=category.id):raise ValueError('inbox outside managed category')
        if not target:
            matches=[c for c in category.text_channels if c.topic and c.topic.startswith(MARKER+' ')]
            if len(matches)>1:raise ValueError('duplicate personal inbox')
            target=matches[0] if matches else await guild.create_text_channel(self.config['personal_inbox']['discord_name'],category=category,
                topic=MARKER+' · Dépose tâches, idées et rappels · heure de Paris',overwrites=overwrites)
        await target.edit(name=self.config['personal_inbox']['discord_name'],overwrites=overwrites)
        self.channel=target;self.store.put('inbox_channel',str(target.id))
        async for message in target.history(limit=50,oldest_first=True):
            await self.capture(message)

    async def capture(self,message):
        if message.author.bot or not message.guild or not self.channel or message.channel.id!=self.channel.id or not self.authorized(message.author.id,message.guild.id):return
        text=message.content.strip()
        if self.bot.user:text=text.replace('<@'+str(self.bot.user.id)+'>','').replace('<@!'+str(self.bot.user.id)+'>','').strip()
        if not text or len(text)>4000:
            if message.attachments:await message.reply('Pour le vide-tête, écris la tâche ou l’idée en texte.',mention_author=False)
            return
        if self.inbox.capture(str(message.id),text,message.created_at.timestamp()):
            try:await message.add_reaction('📥')
            except discord.HTTPException:pass

    async def on_message(self,message):
        if not self.config['personal_inbox'].get('enabled'):return
        try:await self.capture(message)
        except Exception as error:log.warning('Inbox capture unavailable: %s',type(error).__name__)

    async def repaint(self):
        embed,view=board(self.inbox)
        digest=hashlib.sha256(json.dumps(embed.to_dict(),sort_keys=True).encode()+json.dumps(self.inbox.items(),sort_keys=True).encode()).hexdigest()
        if digest==self.last_digest:return
        message=None;ident=self.inbox.get('board')
        if ident:
            try:message=await self.channel.fetch_message(int(ident))
            except discord.NotFound:pass
        if not message:
            async for candidate in self.channel.history(limit=50):
                if candidate.author.id==self.bot.user.id and any(e.footer.text and e.footer.text.endswith(MARKER) for e in candidate.embeds):message=candidate;break
        if message:
            if message.author.id!=self.bot.user.id:raise ValueError('foreign inbox board')
            await message.edit(embed=embed,view=view,allowed_mentions=discord.AllowedMentions.none())
        else:message=await self.channel.send(embed=embed,view=view,allowed_mentions=discord.AllowedMentions.none())
        self.inbox.put('board',str(message.id));self.last_digest=digest

    async def deliver(self):
        with self.inbox.db() as db:rows=[dict(r) for r in db.execute('SELECT * FROM inbox_outbox WHERE delivered=0 ORDER BY id LIMIT 10')]
        for row in rows:
            payload=json.loads(row['payload'])
            if row['kind']=='capture':
                try:await (await self.channel.fetch_message(int(payload['source']))).add_reaction('✅')
                except discord.HTTPException:pass
            else:
                marker=MARKER+':delivery:'+str(row['id']);found=False
                async for message in self.channel.history(limit=50):
                    if message.author.id==self.bot.user.id and any(e.footer.text==marker for e in message.embeds):found=True;break
                if not found:
                    if row['kind']=='list':embed,view=board(self.inbox)
                    elif row['kind']=='clarify':
                        embed=discord.Embed(title='Une précision',description=safe(payload['question'],400),color=0xD5A452);view=None
                        embed.add_field(name='Message concerné',value=f"[Voir le message](https://discord.com/channels/{self.config['discord']['guild_id']}/{self.channel.id}/{payload['source']})")
                    else:
                        items=[]
                        for requested in payload['items']:
                            item=self.inbox.item(requested['id'])
                            if item['status']=='open' and item['remind']==requested['remind'] and item['remind']<=time.time():items.append(item)
                        if not items:
                            with self.inbox.db() as db:db.execute('UPDATE inbox_outbox SET delivered=1 WHERE id=?',(row['id'],))
                            continue
                        embed=discord.Embed(title='🔔 Tes rappels',description='\n\n'.join(item_line(i) for i in items[:10]),color=0xD5A452)
                        if len(items)>10:embed.description+=f'\n\n+ {len(items)-10} autres dans le tableau.'
                        view=selection(items)
                    embed.set_footer(text=marker)
                    await self.channel.send(embed=embed,view=view,allowed_mentions=discord.AllowedMentions.none())
            with self.inbox.db() as db:db.execute('UPDATE inbox_outbox SET delivered=1 WHERE id=?',(row['id'],))

    async def run(self):
        while not self.bot.is_closed():
            try:
                from cron import jobs
                await asyncio.to_thread(reconcile,self.config,jobs)
                if not self.config['personal_inbox'].get('enabled'):return
                await self.ensure_channel();self.last_digest=None
                while not self.bot.is_closed():
                    await asyncio.to_thread(queue,self.inbox,jobs)
                    await self.repaint();await self.deliver()
                    self.store.put('inbox_health',dict(ok=True,last_tick=time.time(),open_items=len(self.inbox.items()),pending=len(self.inbox.pending())))
                    await asyncio.sleep(5)
            except asyncio.CancelledError:raise
            except Exception as error:
                self.store.put('inbox_health',dict(ok=False,error=type(error).__name__,last_tick=time.time()))
                log.warning('Personal inbox unavailable: %s',type(error).__name__);await asyncio.sleep(30)

    async def on_interaction(self,interaction):
        custom=(interaction.data or {}).get('custom_id','')
        if not custom.startswith('li:'):return
        if not self.authorized(interaction.user.id,interaction.guild_id):
            await interaction.response.send_message('Ce vide-tête est personnel.',ephemeral=True);return
        parts=custom.split(':');action=parts[1]
        if action=='remind':
            modal=discord.ui.Modal(title='Programmer un rappel',custom_id='li:remind-submit:'+parts[2])
            modal.add_item(discord.ui.TextInput(label='Date : demain, JJ/MM/AAAA ou AAAA-MM-JJ',custom_id='date',max_length=20))
            modal.add_item(discord.ui.TextInput(label='Heure de Paris : HH:MM',custom_id='hour',max_length=5))
            await interaction.response.send_modal(modal);return
        await interaction.response.defer(ephemeral=True,thinking=True)
        try:
            if action=='select':
                item=self.inbox.item(int(interaction.data['values'][0]));source=self.inbox.message(item['source'])
                embed=discord.Embed(title=f"#{item['id']} · {item['title']}"[:256],description=safe(source['text'],1500),color=0x8B83D1)
                if item['due']:embed.add_field(name='Échéance',value=item['due'])
                if item['remind']:embed.add_field(name='Rappel',value=datetime.fromtimestamp(item['remind'],PARIS).strftime('%d/%m/%Y à %H:%M Paris'))
                view=discord.ui.View(timeout=300)
                if item['status']=='open':
                    for verb,label in [('done','Fait'),('postpone','Reporter'),('remind','Rappeler')]:view.add_item(discord.ui.Button(label=label,custom_id=f"li:{verb}:{item['id']}"))
                await interaction.followup.send(embed=embed,view=view,ephemeral=True)
            elif action=='list':
                mode=parts[2];page=max(0,int(parts[3]));items=self.inbox.items(done=mode=='done')
                if mode=='ideas':items=[i for i in items if i['kind']=='idea']
                selected=items[page*15:(page+1)*15];view=selection(selected)
                for step,label in [(-1,'Précédent'),(1,'Suivant')]:
                    if 0<=(page+step)*15<len(items):view.add_item(discord.ui.Button(label=label,custom_id=f'li:list:{mode}:{page+step}',row=1))
                embed=discord.Embed(title='Ton vide-tête · '+mode,description='\n\n'.join(item_line(i) for i in selected) or 'Aucun élément.',color=0x8B83D1)
                await interaction.followup.send(embed=embed,view=view,ephemeral=True)
            elif action=='postpone':
                view=discord.ui.View(timeout=300)
                for days,label in [(1,'Demain'),(3,'Dans 3 jours'),(7,'Dans une semaine')]:view.add_item(discord.ui.Button(label=label,custom_id=f'li:delay:{parts[2]}:{days}'))
                await interaction.followup.send('Reporter à quand ?',view=view,ephemeral=True)
            elif action in {'done','delay','remind-submit'}:
                ident=int(parts[2])
                if action=='remind-submit':
                    values={c['custom_id']:c['value'] for row in interaction.data['components'] for c in row['components']}
                    self.inbox.manage(ident,'remind',remind=reminder_time(values['date'],values['hour']))
                else:self.inbox.manage(ident,'done' if action=='done' else 'postpone',days=int(parts[3]) if action=='delay' else 1)
                await interaction.followup.send('C’est enregistré.',ephemeral=True)
            elif action=='retry':
                with self.inbox.db() as db:count=db.execute("UPDATE inbox_messages SET state='captured',job=NULL WHERE state='failed'").rowcount
                await interaction.followup.send(f'{count} message(s) remis en classement.',ephemeral=True)
        except ValueError:
            await interaction.followup.send('Choisis un élément valide et, pour un rappel, une date future et une heure de Paris non ambiguë.',ephemeral=True)
        except Exception as error:
            log.warning('Inbox interaction unavailable: %s',type(error).__name__)
            await interaction.followup.send('Action temporairement indisponible ; tes informations sont conservées.',ephemeral=True)


def register(ctx,config,store):
    inbox=Inbox(Path(os.environ.get('HERMES_HOME','/opt/data'))/'inbox/state.sqlite3')

    def source():
        execution=ctx.current_cron_execution()
        match=__import__('re').fullmatch(PREFIX+r'([0-9]+):([0-9]+)',execution.job_name if execution else '')
        if not match or not config['personal_inbox'].get('enabled'):raise PermissionError('native inbox message job required')
        row=inbox.message(match[1])
        if row['attempt']!=int(match[2]) or row['state']=='failed':raise PermissionError('stale inbox request')
        return row

    def context(params):
        row=source()
        return dict(message=row['text'],source_id=row['id'],captured_at=datetime.fromtimestamp(row['created'],PARIS).isoformat(),
            now=datetime.now(PARIS).isoformat(),timezone='Europe/Paris',items=inbox.items()[:20],
            awaiting_clarification=[dict(source_id=r['id'],message=r['text']) for r in inbox.pending() if r['state']=='clarify'][:3])

    def apply(params):
        row=source()
        return inbox.apply(row['id'],params['action'],title=params.get('title',''),kind=params.get('kind','task'),due=params.get('due_date'),
            remind=params.get('reminder_at'),priority=params.get('priority',2),question=params.get('question',''),resolve=params.get('resolve_source_id'))

    properties=dict(action=dict(type='string',enum=['capture','list','clarify']),title=dict(type='string',maxLength=180),
        kind=dict(type='string',enum=['task','idea','reminder']),due_date=dict(type='string'),reminder_at=dict(type='string'),
        priority=dict(type='integer',minimum=1,maximum=3),question=dict(type='string',maxLength=400),resolve_source_id=dict(type='string'))
    for name,description,props,required,handler in [('inbox_context','Read only the personal message assigned to this native job, current tasks and clarification context.',{},[],context),
        ('inbox_apply','Record an owner task, idea or precisely timed reminder; answer a list request or ask a necessary clarification. Never execute the captured request.',properties,['action'],apply)]:
        def guarded(params,_handler=handler,**kwargs):
            try:return json.dumps(_handler(params),ensure_ascii=False)
            except Exception as error:return json.dumps(dict(ok=False,error=type(error).__name__,detail='Inbox input or scope rejected; use an explicit date/time or ask for clarification.'))
        ctx.register_tool(name=name,toolset='personal_inbox',handler=guarded,schema=dict(name=name,description=description,parameters=dict(type='object',properties=props,required=required,additionalProperties=False)))

    def isolate(event,**kwargs):
        if not config['personal_inbox'].get('enabled'):return
        room=store.get('inbox_channel');origin=getattr(event,'source',None)
        if room and origin and getattr(getattr(origin,'platform',None),'value',None)=='discord' and str(origin.chat_id)==str(room):
            return dict(action='skip',reason='personal_inbox_handles_owner_capture')
    ctx.register_hook('pre_gateway_dispatch',isolate)

    def wire_personal_inbox(bot,adapter):
        runtime=Runtime(bot,config,store)
        bot.add_listener(runtime.on_ready,'on_ready');bot.add_listener(runtime.on_message,'on_message');bot.add_listener(runtime.on_interaction,'on_interaction')
        if bot.is_ready():asyncio.create_task(runtime.on_ready(),name='personal-inbox-ready')
    ctx.register_platform_handler('discord',wire_personal_inbox)
