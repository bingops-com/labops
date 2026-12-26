"""Maintain Spotify authorization only; no Spotify content or tool is given to the LLM."""
import asyncio
import logging
import os
import time
from pathlib import Path
from .spotify_client import Client,SpotifyError
from .spotify_oauth import Consent,start_server

log=logging.getLogger(__name__)


class Runtime:
    def __init__(self,bot,store,*,hosted=False):
        self.bot,self.store=bot,store
        self.client=Client(Path(os.environ.get('HERMES_HOME','/opt/data'))/'integrations/spotify/credentials.json')
        self.task=None
        self.server_task=None;self.hosted=hosted;self.changed=asyncio.Event()

    async def on_ready(self):
        if not self.task or self.task.done():self.task=asyncio.create_task(self.run(),name='labops-spotify-credentials')
        if self.hosted and (not self.server_task or self.server_task.done()):
            self.server_task=asyncio.create_task(self.serve(),name='labops-spotify-oauth')

    async def serve(self):
        while not self.bot.is_closed():
            runner=None
            try:
                consent=Consent(self.client.path.parents[2],lock=self.client.lock)
                runner=await start_server(consent,self.changed.set)
                while not self.bot.is_closed():
                    self.store.put('spotify_callback_health',dict(ok=True,last_tick=time.time()))
                    await asyncio.sleep(30)
            except asyncio.CancelledError:raise
            except Exception as error:
                self.store.put('spotify_callback_health',dict(ok=False,error='callback_unavailable',last_tick=time.time()))
                log.warning('Spotify consent callback unavailable: %s',type(error).__name__)
            finally:
                if runner:await runner.cleanup()
            await asyncio.sleep(30)

    async def run(self):
        while not self.bot.is_closed():
            delay=300
            self.changed.clear()
            try:
                if not self.client.configured():
                    state=dict(configured=False,connected=False,authorization_required=True)
                else:
                    await asyncio.to_thread(self.client.token)
                    state=dict(configured=True,connected=True,authorization_required=False)
                self.store.put('spotify_auth_health',dict(state,last_tick=time.time()))
            except asyncio.CancelledError:raise
            except SpotifyError as error:
                if error.retry_after:delay=max(300,error.retry_after)
                self.store.put('spotify_auth_health',dict(configured=True,connected=False,
                    authorization_required=error.code in {'invalid_grant','reauthorization_required'},error=error.code,http_status=error.status,last_tick=time.time()))
                log.warning('Spotify credential maintenance unavailable: %s (%s)',error.code,error.status)
            except Exception as error:
                self.store.put('spotify_auth_health',dict(configured=self.client.configured(),connected=False,
                    authorization_required=False,error='local_maintenance_failed',last_tick=time.time()))
                log.warning('Spotify credential maintenance failed: %s',type(error).__name__)
            try:await asyncio.wait_for(self.changed.wait(),timeout=delay)
            except asyncio.TimeoutError:pass


def register(ctx,config,store):
    def wire_spotify_credentials(bot,adapter):
        runtime=Runtime(bot,store,hosted=config.get('spotify',{}).get('hosted_oauth',False))
        bot.add_listener(runtime.on_ready,'on_ready')
        if bot.is_ready():asyncio.create_task(runtime.on_ready(),name='spotify-credentials-ready')
    ctx.register_platform_handler('discord',wire_spotify_credentials)
