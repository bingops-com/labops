"""Maintain Spotify authorization only; no Spotify content or tool is given to the LLM."""
import asyncio
import logging
import os
import time
from pathlib import Path
from .spotify_client import Client,SpotifyError

log=logging.getLogger(__name__)


class Runtime:
    def __init__(self,bot,store):
        self.bot,self.store=bot,store
        self.client=Client(Path(os.environ.get('HERMES_HOME','/opt/data'))/'integrations/spotify/credentials.json')
        self.task=None

    async def on_ready(self):
        if self.task and not self.task.done():return
        self.task=asyncio.create_task(self.run(),name='labops-spotify-credentials')

    async def run(self):
        while not self.bot.is_closed():
            delay=300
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
            await asyncio.sleep(delay)


def register(ctx,config,store):
    def wire_spotify_credentials(bot,adapter):
        runtime=Runtime(bot,store)
        bot.add_listener(runtime.on_ready,'on_ready')
        if bot.is_ready():asyncio.create_task(runtime.on_ready(),name='spotify-credentials-ready')
    ctx.register_platform_handler('discord',wire_spotify_credentials)
