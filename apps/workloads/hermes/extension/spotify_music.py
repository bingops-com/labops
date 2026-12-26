"""Deterministic Spotify catalogue discovery. Native no_agent cron entry point.

Spotify metadata stays in this connector and its dedicated Discord renderer,
never in briefing sources, model tools, prompts or native script stdout.
"""
import hashlib
import json
import os
import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from .spotify_client import Client,SpotifyError,credential_lock,request_json
    from .core import parse_yaml
except ImportError:
    from spotify_client import Client,SpotifyError,credential_lock,request_json
    from core import parse_yaml

JOB='labops-music:daily'
SCRIPT='/opt/data/scripts/labops-music/spotify_music.py'
IDENT=re.compile(r'^[A-Za-z0-9]{22}$')


def signature(track):
    title=unicodedata.normalize('NFKD',str(track.get('name',track.get('title','')))).casefold()
    title=re.sub(r'\([^)]*\)|\[[^]]*\]','',title)
    title=re.split(r'\s[-–—]\s',title)[0]
    title=''.join(c for c in title if c.isalnum())
    artists=track.get('artists',[])
    primary=artists[0].get('name','') if artists else track.get('artist','').split(', ')[0]
    primary=''.join(c for c in unicodedata.normalize('NFKD',str(primary or '')).casefold() if c.isalnum())
    return primary+':'+title


def reconcile(config,api):
    cfg=config.get('music_briefing',{})
    existing=next((j for j in api.list_jobs(True) if j.get('name')==JOB),None)
    if not cfg.get('enabled',False):
        if existing and existing.get('enabled',True):api.pause_job(existing['id'],reason='disabled in Git')
        return
    desired=dict(prompt='',schedule=cfg['schedule'],timezone=config['timezone'],script=SCRIPT,
        interpreter='/opt/hermes/.venv/bin/python',no_agent=True,deliver='local',catch_up=False,
        grace_minutes=0,wrap_response=False,enabled_toolsets=[])
    if not existing:api.create_job(name=JOB,**desired);return
    changes={k:v for k,v in desired.items() if (existing.get(k,{}).get('expr') if k=='schedule' and isinstance(existing.get(k),dict) else existing.get(k))!=v}
    if not existing.get('enabled',True):changes.update(enabled=True,state='scheduled',paused_reason=None)
    if changes:api.update_job(existing['id'],changes)


class State:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=DELETE;
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS editions(id INTEGER PRIMARY KEY,day TEXT NOT NULL,payload TEXT NOT NULL,delivered INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS votes(track TEXT PRIMARY KEY,artist TEXT NOT NULL,score INTEGER NOT NULL,saved INTEGER NOT NULL,payload TEXT NOT NULL);
            ''')
        os.chmod(self.path,0o600)

    @contextmanager
    def db(self):
        connection=sqlite3.connect(self.path,timeout=30);connection.row_factory=sqlite3.Row
        try:
            with connection:yield connection
        finally:connection.close()

    def get(self,key,default=None):
        with self.db() as db:row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self,key,value):
        with self.db() as db:db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(key,json.dumps(value)))

    def latest(self):
        with self.db() as db:row=db.execute('SELECT * FROM editions ORDER BY id DESC LIMIT 1').fetchone()
        return dict(row,tracks=json.loads(row['payload'])) if row else None

    def history(self):
        with self.db() as db:return [dict(r,tracks=json.loads(r['payload'])) for r in db.execute('SELECT * FROM editions ORDER BY id DESC LIMIT 7')]

    def excluded(self):
        with self.db() as db:
            rows=db.execute('SELECT payload FROM editions').fetchall()
            votes=db.execute('SELECT track,score,saved FROM votes').fetchall()
        return {t['id'] for r in rows for t in json.loads(r['payload'])}|{r['track'] for r in votes if r['score']<0 or r['saved']}

    def previous(self):
        with self.db() as db:
            rows=db.execute('SELECT payload FROM editions').fetchall()
            saved=db.execute('SELECT payload FROM votes WHERE saved=1 OR score<0').fetchall()
        return [t for r in rows for t in json.loads(r[0])]+[json.loads(r[0]) for r in saved]

    def preferences(self):
        with self.db() as db:return {r['artist']:r['score'] for r in db.execute('SELECT artist,SUM(score) AS score FROM votes GROUP BY artist')}

    def vote(self,edition,index,action):
        if action not in {'save','more','less'}:raise ValueError('unsupported music preference')
        with self.db() as db:
            row=db.execute('SELECT payload FROM editions WHERE id=?',(int(edition),)).fetchone()
            if not row:raise ValueError('unknown edition')
            tracks=json.loads(row[0])
            if not 0<=index<len(tracks):raise ValueError('unknown track')
            track=tracks[index];old=db.execute('SELECT score,saved FROM votes WHERE track=?',(track['id'],)).fetchone()
            score=old['score'] if old else 0;saved=old['saved'] if old else 0
            if action=='save':saved=1
            else:score=1 if action=='more' else -1
            db.execute('INSERT OR REPLACE INTO votes VALUES(?,?,?,?,?)',(track['id'],track['artist_id'],score,saved,json.dumps(track)))

    def favorites(self):
        with self.db() as db:return [json.loads(r[0]) for r in db.execute('SELECT payload FROM votes WHERE saved=1 ORDER BY rowid DESC LIMIT 15')]


class Discovery:
    def __init__(self,home,config,*,get=None):
        self.cfg=config['music_briefing'];self.config=config
        directory=Path(home)/'integrations/spotify'
        self.state=State(directory/'music.sqlite3')
        self.client=Client(directory/'credentials.json')
        self.calls=0
        self.get=get or self._get

    def _get(self,path):
        for attempt in range(2):
            self.calls+=1
            if self.calls>self.cfg.get('max_api_calls',400):raise SpotifyError('api_budget_exhausted')
            try:return request_json('https://api.spotify.com/v1/'+path,access_token=self.client.token())
            except SpotifyError as error:
                if attempt or error.status not in {502,503,504}:raise
                time.sleep(.5)

    def personal_playlists(self,owner):
        result={};offset=0
        for _ in range(100):
            page=self.get(f'me/playlists?limit=50&offset={offset}')
            for playlist in page.get('items',[]):
                if playlist.get('owner',{}).get('id')==owner:
                    if not IDENT.fullmatch(playlist.get('id','')) or not playlist.get('snapshot_id'):raise SpotifyError('invalid_playlist_metadata')
                    result[playlist['id']]=playlist['snapshot_id']
            if not page.get('next'):return result
            offset+=50
        raise SpotifyError('library_incomplete')

    def library(self):
        # Membership must be fresh and complete for every publication, including
        # owner refreshes. Never use an old or truncated cache for exclusion.
        owner=self.get('me').get('id')
        if not owner:raise SpotifyError('owner_identity_unavailable')
        snapshots=self.personal_playlists(owner)
        known=set();isrcs=set();signatures=set();artists={};pages=0
        maximum=self.cfg.get('max_playlist_pages',200)
        for ident in snapshots:
            offset=0
            while True:
                if pages>=maximum:raise SpotifyError('library_incomplete')
                pages+=1
                data=self.get(f'playlists/{ident}/items?limit=50&offset={offset}')
                if not isinstance(data.get('items'),list):raise SpotifyError('library_incomplete')
                for row in data.get('items',[]):
                    track=(row.get('item') or row.get('track') or {}) if isinstance(row,dict) else {}
                    if not track:raise SpotifyError('unreadable_playlist_item')
                    if track.get('type')!='track':continue
                    signatures.add(signature(track))
                    for track_id in [track.get('id',''),(track.get('linked_from') or {}).get('id','')]:
                        if IDENT.fullmatch(str(track_id or '')):known.add(track_id)
                    if (track.get('external_ids') or {}).get('isrc'):isrcs.add(track['external_ids']['isrc'].upper())
                    for artist in track.get('artists',[]):
                        if IDENT.fullmatch(str(artist.get('id') or '')):artists[artist['id']]=str(artist.get('name',''))[:180]
                if not data.get('next'):break
                offset+=50
        if not artists:raise SpotifyError('no_accessible_music')
        return dict(known=known,isrcs=isrcs,signatures=signatures,artists=artists,owner=owner,snapshots=snapshots,readable_playlists=len(snapshots))

    def prepare(self,*,refresh=False,day=None):
        # Concurrent native cron, owner refresh and operator startup are idempotent.
        with credential_lock(self.state.path.with_name('music-run.sqlite3')):
            self.calls=0
            day=day or datetime.now(ZoneInfo(self.config['timezone'])).date().isoformat()
            latest=self.state.latest()
            if latest and latest['day']==day and not refresh:return dict(ok=True,count=len(latest['tracks']),already_prepared=True)
            library=self.library();excluded=set(library['known'])|self.state.excluded()
            votes=self.state.preferences()
            salt=day+str(latest['id'] if refresh and latest else '')
            artists=sorted((a for a in library['artists'] if votes.get(a,0)>=0),
                key=lambda a:int(hashlib.sha256((salt+a).encode()).hexdigest(),16)//(1+min(3,max(0,votes.get(a,0)))))
            previous=self.state.previous()
            blocked_signatures=library['signatures']|{t.get('signature','') for t in previous}
            blocked_isrcs=library['isrcs']|{t.get('isrc','') for t in previous}
            picks=[];extra=[]

            def validate(candidate):
                try:full=self.get('tracks/'+candidate['id']+'?market=FR')
                except SpotifyError as error:
                    if error.status in {403,404}:return None
                    raise
                if full.get('id')!=candidate['id'] or full.get('is_playable') is False:return None
                sig=signature(full);isrc=(full.get('external_ids') or {}).get('isrc','').upper()
                if sig in blocked_signatures or (isrc and isrc in blocked_isrcs):return None
                if any(i in library['known'] for i in [full.get('id'),(full.get('linked_from') or {}).get('id')]):return None
                blocked_signatures.add(sig)
                if isrc:blocked_isrcs.add(isrc)
                return dict(candidate,signature=sig,isrc=isrc)
            for artist in artists[:self.cfg.get('max_artists_per_run',16)]:
                try:albums=self.get(f'artists/{artist}/albums?include_groups=album,single&limit=5&market=FR').get('items',[])
                except SpotifyError as error:
                    if error.status in {403,404}:continue
                    raise
                selected=None
                for album in sorted(albums,key=lambda a:a.get('release_date',''),reverse=True)[:3]:
                    if not IDENT.fullmatch(album.get('id','')):continue
                    try:tracks=self.get(f"albums/{album['id']}/tracks?limit=50&market=FR").get('items',[])
                    except SpotifyError as error:
                        if error.status in {403,404}:continue
                        raise
                    candidates=[]
                    for track in tracks:
                        ident=track.get('id','');performers=track.get('artists',[])
                        if not IDENT.fullmatch(ident) or ident in excluded or track.get('is_playable') is False or not track.get('name'):continue
                        if artist not in {a.get('id') for a in performers}:continue
                        if signature(track) in blocked_signatures:continue
                        excluded.add(ident)
                        candidates.append(dict(id=ident,title=str(track['name'])[:180],artist=', '.join(str(a.get('name','')) for a in performers)[:180],
                            artist_id=artist,url='https://open.spotify.com/track/'+ident,date=album.get('release_date','')))
                    candidates.sort(key=lambda t:hashlib.sha256((day+t['id']).encode()).hexdigest())
                    for index,candidate in enumerate(candidates):
                        selected=validate(candidate)
                        if selected:
                            picks.append(selected);extra.extend(candidates[index+1:]);break
                    if selected:break
                if len(picks)==5:break
            for candidate in extra:
                if len(picks)==5:break
                selected=validate(candidate)
                if selected:picks.append(selected)
            # Keep the last complete edition rather than invent or pad a weak result.
            if len(picks)!=5:raise SpotifyError('insufficient_unseen_tracks')
            if self.personal_playlists(library['owner'])!=library['snapshots']:raise SpotifyError('playlists_changed_retry')
            with self.state.db() as db:
                ident=db.execute('INSERT INTO editions(day,payload) VALUES(?,?)',(day,json.dumps(picks))).lastrowid
                db.execute("DELETE FROM editions WHERE day<date(?,'-90 days') AND delivered=1",(day,))
            self.state.put('collection',dict(collected=time.time(),known_tracks=len(library['known']),artists=len(library['artists']),
                readable_playlists=library['readable_playlists'],complete=True))
            return dict(ok=True,count=5,edition=ident)


def main():
    try:
        config=parse_yaml(Path(os.environ.get('BRIEFING_CONFIG','/etc/labops-briefings/briefings.yaml')).read_text())
        if not config.get('music_briefing',{}).get('enabled'):print(json.dumps(dict(ok=True,disabled=True)));return 0
        print(json.dumps(Discovery(os.environ.get('HERMES_HOME','/opt/data'),config).prepare()));return 0
    except SpotifyError as error:
        print(json.dumps(dict(ok=False,error=error.code,http_status=error.status)));return 1
    except Exception as error:
        print(json.dumps(dict(ok=False,error_type=type(error).__name__)));return 1


if __name__=='__main__':raise SystemExit(main())
