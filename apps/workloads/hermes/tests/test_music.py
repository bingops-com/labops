"""Offline discovery, strict personal-playlist exclusion and Discord ownership."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit
from unittest.mock import AsyncMock,Mock
from test_briefings import HERE
from labops_daily_test import spotify_music as music,music_ui
from labops_daily_test.spotify_client import SpotifyError


def ident(n):return 'TEST'+str(n).zfill(18)


class Catalog:
    def __init__(self):
        self.tracks={};self.known=[];self.album_tracks={};self.snapshot='TEST_ONLY_SNAPSHOT';self.calls=[];self.change=False
        for i in range(6):
            artist=dict(id=ident(100+i),name='TEST_ONLY_ARTIST_'+str(i))
            known=dict(id=ident(300+i),name='TEST_ONLY_KNOWN_'+str(i),type='track',artists=[artist],external_ids=dict(isrc='TEST_ONLY_ISRC_'+str(i)))
            self.known.append(known);self.tracks[known['id']]=known
            variant=dict(known,id=ident(500+i),name='TEST_ONLY_DIFFERENT_TITLE_'+str(i))
            remaster=dict(known,id=ident(600+i),name=known['name']+' - 2026 Remaster')
            new=[dict(known,id=ident(400+10*i+j),name='TEST_ONLY_NEW_'+str(i)+'_'+str(j),external_ids=dict(isrc='TEST_ONLY_NEW_ISRC_'+str(i)+'_'+str(j))) for j in range(3)]
            for track in [variant,remaster,*new]:self.tracks[track['id']]=track
            self.album_tracks[ident(200+i)]=[known,variant,remaster,*new]

    def get(self,path):
        self.calls.append(path);parsed=urlsplit('https://fake.invalid/'+path);parts=parsed.path.strip('/').split('/');q=parse_qs(parsed.query)
        if parts==['me']:return dict(id='TEST_ONLY_OWNER')
        if parts==['me','playlists']:
            return dict(items=[dict(id=ident(1),owner=dict(id='TEST_ONLY_OWNER'),snapshot_id=self.snapshot),
                dict(id=ident(2),owner=dict(id='TEST_ONLY_OTHER_OWNER'),snapshot_id='TEST_ONLY_OTHER_SNAPSHOT')],next=None)
        if parts[0]=='playlists':
            if parts[1]!=ident(1):raise AssertionError('Do not access non-personal playlists')
            offset=int(q.get('offset',['0'])[0])
            return dict(items=[dict(item=t) for t in self.known] if offset==0 else [],next=None)
        if parts[0]=='artists':
            if self.change:self.snapshot='TEST_ONLY_CHANGED_SNAPSHOT'
            i=int(parts[1][4:])-100
            return dict(items=[dict(id=ident(200+i),release_date='2026-11-01')])
        if parts[0]=='albums':return dict(items=self.album_tracks[parts[1]],next=None)
        if parts[0]=='tracks':return self.tracks[parts[1]]
        raise AssertionError('Unexpected endpoint')


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.catalog=Catalog()
        self.config=dict(timezone='Europe/Paris',music_briefing=dict(enabled=True,schedule='57 7 * * *',max_playlist_pages=200,max_artists_per_run=16))
        self.discovery=music.Discovery(self.temp.name,self.config,get=self.catalog.get)

    def test_exactly_five_unknown_recordings_direct_links_and_idempotent_daily_run(self):
        result=self.discovery.prepare(day='2026-12-03')
        self.assertEqual(result['count'],5)
        tracks=self.discovery.state.latest()['tracks']
        self.assertEqual(len({t['artist_id'] for t in tracks}),5)
        for track in tracks:
            self.assertTrue(track['title'].startswith('TEST_ONLY_NEW_'))
            self.assertEqual(track['url'],'https://open.spotify.com/track/'+track['id'])
            self.assertNotIn(track['id'],{t['id'] for t in self.catalog.known})
        count=len(self.catalog.calls)
        self.assertTrue(self.discovery.prepare(day='2026-12-03')['already_prepared'])
        self.assertEqual(len(self.catalog.calls),count)
        self.assertNotIn('TEST_ONLY',json.dumps(result))

    def test_refresh_rereads_membership_and_never_reuses_previous_editions(self):
        self.discovery.prepare(day='2026-12-03')
        previous={t['id'] for t in self.discovery.state.latest()['tracks']}
        extra=next(t for t in self.catalog.tracks.values() if t['name'].startswith('TEST_ONLY_NEW_') and t['id'] not in previous)
        self.catalog.known.append(extra)
        self.discovery.prepare(day='2026-12-03',refresh=True)
        selected={t['id'] for t in self.discovery.state.latest()['tracks']}
        self.assertFalse(selected&previous);self.assertNotIn(extra['id'],selected)

    def test_shared_isrc_with_different_title_is_excluded(self):
        for album in self.catalog.album_tracks.values():
            known_isrc=album[0]['external_ids']['isrc']
            for track in album:track['external_ids']['isrc']=known_isrc
        with self.assertRaises(SpotifyError) as error:self.discovery.prepare(day='2026-12-03')
        self.assertEqual(error.exception.code,'insufficient_unseen_tracks');self.assertIsNone(self.discovery.state.latest())

    def test_full_personal_playlist_pagination_is_required(self):
        original=self.catalog.get
        def partial(path):
            value=original(path)
            if path.startswith('playlists/'):value['next']='https://api.spotify.com/v1/next'
            return value
        self.discovery.get=partial;self.discovery.cfg['max_playlist_pages']=1
        with self.assertRaises(SpotifyError) as error:self.discovery.prepare(day='2026-12-03')
        self.assertEqual(error.exception.code,'library_incomplete');self.assertIsNone(self.discovery.state.latest())

    def test_playlist_edit_during_selection_cancels_publication(self):
        self.catalog.change=True
        with self.assertRaises(SpotifyError) as error:self.discovery.prepare(day='2026-12-03')
        self.assertEqual(error.exception.code,'playlists_changed_retry');self.assertIsNone(self.discovery.state.latest())

    def test_personal_playlist_read_error_is_not_silently_skipped(self):
        original=self.catalog.get
        def denied(path):
            if path.startswith('playlists/'):raise SpotifyError('http_error',403)
            return original(path)
        self.discovery.get=denied
        with self.assertRaises(SpotifyError):self.discovery.prepare(day='2026-12-03')
        self.assertIsNone(self.discovery.state.latest())

    def test_explicit_feedback_is_idempotent_and_saved_tracks_survive_archive_removal(self):
        self.discovery.prepare(day='2026-12-03');edition=self.discovery.state.latest()
        for _ in range(2):self.discovery.state.vote(edition['id'],0,'more')
        track=edition['tracks'][0]
        self.assertEqual(self.discovery.state.preferences()[track['artist_id']],1)
        self.discovery.state.vote(edition['id'],0,'save')
        with self.discovery.state.db() as db:db.execute('DELETE FROM editions')
        self.assertEqual(self.discovery.state.favorites()[0]['id'],track['id'])
        self.assertIn(track['id'],self.discovery.state.excluded())

    def test_unicode_remaster_and_featured_titles_match_existing_song(self):
        artist=[dict(name='TEST_ONLY_ARTIST',id=ident(100))]
        a=dict(name='Été (feat. TEST_ONLY_GUEST)',artists=artist)
        b=dict(name='Ete - Remastered 2026',artists=artist)
        self.assertEqual(music.signature(a),music.signature(b))


class MusicDiscordTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_only_buttons_and_old_card_are_preserved_on_collection_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            import os
            from unittest.mock import patch
            config=dict(timezone='Europe/Paris',discord=dict(owner_id='1',guild_id='2'),music_briefing=dict(enabled=True,schedule='57 7 * * *'))
            with patch.dict(os.environ,{'HERMES_HOME':temporary}):runtime=music_ui.Runtime(Mock(),config,Mock())
            runtime.music.prepare=Mock(side_effect=SpotifyError('library_incomplete'))
            def interaction(user):
                return SimpleNamespace(data=dict(custom_id='lm:refresh'),user=SimpleNamespace(id=user),guild_id=2,
                    response=SimpleNamespace(send_message=AsyncMock(),defer=AsyncMock()),followup=SimpleNamespace(send=AsyncMock()))
            denied=interaction(3);await runtime.on_interaction(denied)
            denied.response.send_message.assert_awaited_once();runtime.music.prepare.assert_not_called()
            owner=interaction(1);await runtime.on_interaction(owner)
            self.assertIn('dernière édition',owner.followup.send.call_args.args[0])
            self.assertTrue(owner.followup.send.call_args.kwargs['ephemeral'])

    async def test_card_has_exactly_five_links_and_bounded_controls(self):
        tracks=[dict(id=ident(i),title='TEST_ONLY_TITLE'*20,artist='TEST_ONLY_ARTIST'*20,url='https://open.spotify.com/track/'+ident(i),date='2026-11') for i in range(5)]
        embed,view=music_ui.card(dict(id=1,day='2026-12-03',tracks=tracks))
        self.assertEqual(sum(f.value.count('https://open.spotify.com/track/') for f in embed.fields),5)
        self.assertEqual(len(embed.fields),5);self.assertLess(len(embed),6000)
        self.assertTrue(all(not f.inline and len(f.name)<=256 and len(f.value)<=1024 for f in embed.fields))
        self.assertIn('nov. 2026',embed.fields[0].value)
        self.assertIn('3 déc. 2026',embed.footer.text)
        self.assertNotIn(music_ui.MARKER,embed.footer.text)
        self.assertEqual(len(view.children),4)
        self.assertTrue(all(len(o.label)<=100 and len(o.description)<=100 for o in view.children[0].options))

    async def test_french_release_dates_preserve_partial_precision_and_unknown_dates_stay_absent(self):
        for value,expected in [('2026','2026'),('2026-11','nov. 2026'),('2026-12-03','3 déc. 2026'),('', ''),(None,''),('2026-02-30',''),('2026-13','')]:
            self.assertEqual(music_ui.release_date(value),expected)

    async def test_lost_message_state_recovers_new_or_legacy_card_without_duplicate_send(self):
        import os
        from unittest.mock import patch
        for legacy in [False,True]:
            with self.subTest(legacy=legacy),tempfile.TemporaryDirectory() as temporary:
                config=dict(timezone='Europe/Paris',discord=dict(owner_id='1',guild_id='2'),music_briefing=dict(enabled=True))
                bot=SimpleNamespace(user=SimpleNamespace(id=42))
                with patch.dict(os.environ,{'HERMES_HOME':temporary}):runtime=music_ui.Runtime(bot,config,Mock())
                tracks=[dict(id=ident(i),title='TEST_ONLY_TITLE',artist='TEST_ONLY_ARTIST',url='https://open.spotify.com/track/'+ident(i)) for i in range(5)]
                edition=dict(id=1,day='2026-12-03',tracks=tracks)
                embed,_=music_ui.card(edition)
                if legacy:embed.set_footer(text='Spotify · '+music_ui.MARKER)
                components=[] if legacy else [SimpleNamespace(children=[SimpleNamespace(custom_id='lm:track:1')])]
                message=SimpleNamespace(id=123,author=bot.user,embeds=[embed],components=components,edit=AsyncMock())
                foreign=SimpleNamespace(id=124,author=SimpleNamespace(id=99),embeds=[embed],components=components)
                async def history(**kwargs):
                    for candidate in [foreign,message]:yield candidate
                runtime.channel=SimpleNamespace(history=history,send=AsyncMock())
                await runtime.publish(edition)
                runtime.channel.send.assert_not_awaited();message.edit.assert_awaited_once()
                self.assertEqual(runtime.music.state.get('message'),'123')
