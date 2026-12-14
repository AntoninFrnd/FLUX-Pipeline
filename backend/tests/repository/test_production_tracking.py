"""Tracking metadata remains optional and round-trips through the existing store."""
import tempfile
import unittest
from pathlib import Path

from features.production import api as store
from features.production.api import ref_media as production_ref_media
from tests.repository.test_production_via_repository import _patch_path
from tests.repository._backend import setUpModule, tearDownModule  # noqa: F401


class ProductionTrackingTests(unittest.TestCase):
    def test_cleared_badges_roundtrip_without_losing_steps_or_content(self):
        with tempfile.TemporaryDirectory() as directory:
            with _patch_path(Path(directory) / 'production.json'):
                data = store.default_schema()
                seq = store.add_sequence(data, '010')
                shot = store.add_shot(data, seq['id'], '0010')
                asset = store.add_asset(data, 'char', 'hero')
                for entity in [seq, shot, asset]:
                    row = store.add_step(entity, 'anim', ['anim'])
                    row['known_tasks'] = ['blocking']
                    store.update_step_detail(entity, 'anim', {'status': '', 'assignee': 'TOM', 'notes': 'Keep'})
                    store.update_step_detail(entity, 'anim|blocking', {'status': '', 'comments': [{'id': 'c', 'text': 'Keep'}]})
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                loaded = store.load_production('TRACKING_TEST')
                self.assertEqual(loaded, data)
                for entity in [loaded['sequences'][0], loaded['shots'][0], loaded['assets'][0]]:
                    self.assertEqual(entity['step_details']['anim']['status'], '')
                    self.assertEqual(entity['step_details']['anim']['assignee'], 'TOM')
                    self.assertEqual(entity['steps'][0]['known_tasks'], ['blocking'])

    def test_step_detail_key_keeps_token_case(self):
        # D61: 'anim|oldTree' stays as written (the front reads the same key).
        entity = {}
        store.update_step_detail(entity, 'anim|oldTree', {'notes': 'x'})
        self.assertEqual(list(entity['step_details']), ['anim|oldTree'])

    def test_shot_tracking_and_thumbnail_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with _patch_path(root / 'production.json'):
                data = store.default_schema()
                seq = store.add_sequence(data, '010')
                shot = store.add_shot(data, seq['id'], '0020')
                assets = [store.add_asset(data, 'char', 'hero'), store.add_asset(data, 'env', 'city')]
                shot['assets'] = [{'id': asset['id'], 'ref': asset['name']} for asset in assets]
                shot['label'] = 'Opening'
                for token, status in [('layout', 'APPROVED'), ('anim', 'RTK')]:
                    store.add_step(shot, token, [token])
                    store.update_step_detail(shot, token, {'status': status, 'notes': 'Keep me'})
                shot['dependencies'] = [{'entity_id': assets[0]['id'], 'step': 'rig'}]
                rel = f"_production/thumbnails/{shot['id']}"
                deposited = production_ref_media().deposit(root, rel, 'preview.png', b'preview-image-bytes')
                shot['thumbnail'] = {'rel_path': rel, 'file': deposited['version'] + deposited['ext']}
                data['tracking'] = {'departments': [{'id': 'anim', 'name': 'Animation', 'scope': 'shot', 'active': True, 'fixed': True, 'task_tokens': ['ANIM'], 'statuses': ['TODO', 'WIP', 'RTK', 'APPROVED'], 'depends_on': ['layout']}]}
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                loaded = store.load_production('TRACKING_TEST')
                self.assertEqual(loaded, data)
                self.assertEqual(len(loaded['shots'][0]['assets']), 2)
                self.assertEqual(loaded['shots'][0]['step_details']['anim']['status'], 'RTK')
                thumb = loaded['shots'][0]['thumbnail']
                self.assertEqual(production_ref_media().resolve_file(root, thumb['rel_path'], thumb['file']).read_bytes(), b'preview-image-bytes')

    def test_legacy_empty_projects_need_no_tracking_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            with _patch_path(Path(directory) / 'production.json'):
                data = store.default_schema()
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                loaded = store.load_production('TRACKING_TEST')
                self.assertEqual(loaded['shots'], [])
                self.assertNotIn('tracking', loaded)

    def test_artist_assignments_roundtrip_with_notes_and_statuses(self):
        with tempfile.TemporaryDirectory() as directory:
            with _patch_path(Path(directory) / 'production.json'):
                data = store.default_schema()
                seq = store.add_sequence(data, '010')
                shot = store.add_shot(data, seq['id'], '0010')
                asset = store.add_asset(data, 'char', 'hero')
                for entity in [seq, shot, asset]:
                    store.add_step(entity, 'anim', ['anim'])
                    store.update_step_detail(entity, 'anim', {'status': 'WIP', 'assignee': 'TOM', 'notes': 'Keep'})
                    store.update_step_detail(entity, 'anim|blocking', {'status': 'RTK', 'assignee': 'ANTOINE'})
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                loaded = store.load_production('TRACKING_TEST')
                self.assertEqual(loaded, data)
                for entity in [loaded['sequences'][0], loaded['shots'][0], loaded['assets'][0]]:
                    self.assertEqual(entity['step_details']['anim']['assignee'], 'TOM')
                    self.assertEqual(entity['step_details']['anim|blocking']['assignee'], 'ANTOINE')

    def test_department_configuration_preserves_tasks_reviews_and_existing_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with _patch_path(root / 'production.json'):
                data = store.default_schema()
                asset = store.add_asset(data, 'char', 'hero')
                store.add_step(asset, 'rig', ['rig'])
                store.update_step_detail(asset, 'rig', {'status': 'APPROVED', 'assignee': 'TOM'})
                existing = root / 'assets' / 'char' / 'hero' / 'rig' / 'keep.txt'
                existing.parent.mkdir(parents=True)
                existing.write_text('Keep published files', encoding='utf-8')
                data['tracking'] = {'departments': [{'id': 'new', 'name': 'New dept', 'scope': 'asset', 'fixed': True, 'active': True, 'task_tokens': ['NEW'], 'statuses': ['TODO'], 'depends_on': []}]}
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                self.assertEqual([row['name'] for row in asset['steps']], ['rig'])
                self.assertFalse((existing.parent.parent / 'new').exists())
                data['tracking']['departments'] = []
                self.assertTrue(store.save_production('TRACKING_TEST', data))
                loaded = store.load_production('TRACKING_TEST')
                self.assertEqual(loaded['tracking']['departments'], [])
                self.assertEqual(loaded['assets'][0]['step_details']['rig']['status'], 'APPROVED')
                self.assertEqual(existing.read_text(encoding='utf-8'), 'Keep published files')
