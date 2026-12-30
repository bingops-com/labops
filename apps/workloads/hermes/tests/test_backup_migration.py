"""The existing-world migration changes only the bound session-token reference."""
import copy
import unittest
from test_briefings import HERE, load_script

migration = load_script('backup_session_migration', HERE.parent/'gaas/migrate_world_backup_session_token.py')

class BackupMigrationTests(unittest.TestCase):
    def fixture(self):
        room=dict(metadata=dict(name='room',uid='room-uid'),spec=dict(world=dict(repository='TEST_REPOSITORY',credentialsSecretRef='world-lease')))
        env=[dict(name='RESTIC_REPOSITORY',value='TEST_REPOSITORY')]+[
            dict(name=key,valueFrom=dict(secretKeyRef=dict(name='world-lease',key=key)))
            for key in ['AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','RESTIC_PASSWORD']]
        cron=dict(metadata=dict(uid='cron-uid',resourceVersion='7',labels={'gaming.bingops.com/room-uid':'room-uid'},
            ownerReferences=[dict(apiVersion='gaming.bingops.com/v1alpha1',kind='GameRoom',name='room',uid='room-uid',controller=True)]),
            spec=dict(jobTemplate=dict(spec=dict(template=dict(spec=dict(containers=[dict(command=['/usr/local/bin/backup-server'],env=env)]))))))
        return cron,room

    def test_patch_is_atomic_scoped_and_idempotent(self):
        cron,room=self.fixture();original=copy.deepcopy(cron)
        patch=migration.patch_for(cron,room,'room-uid')
        self.assertEqual(cron,original)
        self.assertEqual([x['op'] for x in patch],['test','test','test','add'])
        self.assertEqual(patch[-1]['value']['valueFrom']['secretKeyRef']['name'],'world-lease')
        cron['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]['env'].append(patch[-1]['value'])
        self.assertEqual(migration.patch_for(cron,room,'room-uid'),[])

    def test_foreign_owner_or_parent_credentials_are_rejected(self):
        cron,room=self.fixture()
        with self.assertRaises(ValueError):migration.patch_for(cron,room,'foreign-owner')
        cron['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]['env'][1]['valueFrom']['secretKeyRef']['name']='parent-credentials'
        with self.assertRaises(ValueError):migration.patch_for(cron,room,'room-uid')
