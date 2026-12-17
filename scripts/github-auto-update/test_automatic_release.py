"""Resolver/source/rerun error cases and changed native publication guards."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import automatic_release as a

SOURCE = 'a' * 40
OLD = 'b' * 40
OTHER = 'c' * 40
NOW = datetime(2026, 10, 25, 4, 0, 0, 123456, tzinfo=timezone.utc)


def release(tag='base-v0.1.3-20261025.1', **kw):
    return {'id': 1, 'tag_name': tag, 'draft': False, 'prerelease': False, **kw}


class ResolverTests(unittest.TestCase):
    def plan(self, **kw):
        args = dict(source=SOURCE, main=SOURCE, package_version='0.1.3', releases=[release()],
                    source_for_tag=lambda tag: OLD, changes_since=lambda old: ['desktop/main.ts'], now=NOW)
        args.update(kw)
        return a.resolve(**args)

    def test_main_push_automatically_increments_patch_without_source_version_commit(self):
        value = self.plan()
        self.assertEqual(value['version'], '0.1.4')
        self.assertEqual(value['sourceVersion'], '0.1.3')
        self.assertEqual(value['sourceSha'], SOURCE)
        self.assertEqual(value['releaseTag'], 'base-v0.1.4-20261025.040000123456')

    def test_explicit_higher_version_and_numeric_latest_release_order(self):
        value = self.plan(package_version='0.2.0', releases=[release('base-v0.1.9-20261025.9'), release('base-v0.1.10-20261025.10')])
        self.assertEqual(value['previousTag'], 'base-v0.1.10-20261025.10')
        self.assertEqual(value['version'], '0.2.0')
        self.assertEqual(self.plan(package_version='0.1.1')['version'], '0.1.4')

    def test_same_version_latest_build_is_numeric_not_lexical(self):
        value = self.plan(releases=[release('base-v0.1.3-20261025.9'), release('base-v0.1.3-20261025.10')])
        self.assertEqual(value['previousTag'], 'base-v0.1.3-20261025.10')

    def test_superseded_main_skips_without_release_requests(self):
        def forbidden(*args): raise AssertionError('Stale source queried tags')
        self.assertEqual(self.plan(main=OTHER, releases=[], source_for_tag=forbidden)['reason'], 'superseded-main')

    def test_same_source_public_release_skips_even_on_later_page_or_older_version(self):
        rows = [release('base-v0.1.4-20261025.2'), release()]
        value = self.plan(releases=rows, source_for_tag=lambda tag: SOURCE if '-0.1.3-' in tag else OLD)
        # The source is bound to an actual tag, not release target_commitish text.
        value = self.plan(releases=rows, source_for_tag=lambda tag: SOURCE if tag.startswith('base-v0.1.3-') else OLD)
        self.assertEqual(value['reason'], 'source-already-published')

    def test_docs_and_tests_only_skip_but_release_workflow_and_scripts_publish(self):
        self.assertEqual(self.plan(changes_since=lambda old: ['README.md', 'docs/test.md', 'tests/unit/test_fixture.py'])['reason'], 'no-program-change')
        for name in ['.github/workflows/base-program-release.yml', 'scripts/github-auto-update/check.py']:
            self.assertTrue(self.plan(changes_since=lambda old: [name])['release'])

    def test_drafts_and_prereleases_never_become_the_previous_baseline(self):
        rows = [release('base-v9.0.0-20261025.8', draft=True), release('base-v8.0.0-20261025.7', prerelease=True), release()]
        self.assertEqual(self.plan(releases=rows)['version'], '0.1.4')

    def test_existing_planned_identity_including_draft_fails_without_overwrite(self):
        rows = [release(), release('base-v0.1.4-20261025.040000123456', draft=True)]
        with self.assertRaises(a.u.UpdateError): self.plan(releases=rows)

    def test_invalid_release_metadata_or_missing_public_baseline_fails(self):
        for rows in [[], [release(draft=True)], [{'message':'denied'}], [release(id='1')]]:
            with self.subTest(rows=rows), self.assertRaises(a.u.UpdateError): self.plan(releases=rows)
        with self.assertRaises(a.u.UpdateError): self.plan(package_version='1.0.0-unsafe')
        with self.assertRaises(a.u.UpdateError): self.plan(source='main')

    def test_paginated_api_requires_success_and_actual_array_pages(self):
        github = a.GitHub()
        result = type('Result', (), {'returncode':0, 'stdout':json.dumps([[release()], [release('base-v0.1.2-20261024.1')]]).encode()})()
        with patch.object(a.subprocess, 'run', return_value=result) as invoked:
            self.assertEqual(len(github.releases()), 2)
            self.assertIn('--paginate', invoked.call_args.args[0]); self.assertIn('--slurp', invoked.call_args.args[0])
        for code, raw in [(1, b'[]'), (0, b'{"message":"denied"}'), (0, b'[]')]:
            result.returncode=code; result.stdout=raw
            with patch.object(a.subprocess,'run',return_value=result), self.assertRaises(a.u.UpdateError): github.releases()

    def test_annotated_and_lightweight_tags_bind_actual_commit_sha(self):
        github = a.GitHub()
        with patch.object(github, 'api', side_effect=[{'object':{'type':'tag','sha':OTHER}}, {'object':{'type':'commit','sha':OLD}}]):
            self.assertEqual(github.tag_source('fixture'), OLD)
        with patch.object(github, 'api', return_value={'object':{'type':'blob','sha':OLD}}), self.assertRaises(a.u.UpdateError): github.tag_source('fixture')

    def test_final_guard_skips_new_main_or_same_source_without_creating_tag(self):
        plan = self.plan(); github = a.GitHub()
        with patch.object(a,'git',return_value=SOURCE), patch.object(github,'main',return_value=OTHER), patch.object(github,'api') as invoked:
            self.assertFalse(a.guard(plan,github,Path('unused'))); invoked.assert_not_called()
        with patch.object(a,'git',return_value=SOURCE), patch.object(github,'main',return_value=SOURCE), patch.object(github,'releases',return_value=[release()]), patch.object(github,'tag_source',return_value=SOURCE), patch.object(github,'api') as invoked:
            self.assertFalse(a.guard(plan,github,Path('unused'))); invoked.assert_not_called()

    def test_final_guard_rejects_advanced_baseline_and_existing_draft(self):
        plan = self.plan(); github = a.GitHub()
        for rows in [[release('base-v0.1.4-20261025.2')], [release(),release(plan['releaseTag'],draft=True)]]:
            with patch.object(a,'git',return_value=SOURCE), patch.object(github,'main',return_value=SOURCE), patch.object(github,'releases',return_value=rows), patch.object(github,'tag_source',return_value=OLD), patch.object(github,'api') as invoked, self.assertRaises(a.u.UpdateError):
                a.guard(plan,github,Path('unused'))
            invoked.assert_not_called()

    def test_final_guard_creates_only_exact_verified_sha_and_rechecks_tag(self):
        plan = self.plan(); github = a.GitHub()
        ref = {'ref':'refs/tags/'+plan['releaseTag'],'object':{'sha':SOURCE}}
        with patch.object(a,'git',return_value=SOURCE), patch.object(github,'main',return_value=SOURCE), patch.object(github,'releases',return_value=[release()]), patch.object(github,'tag_source',side_effect=[OLD,SOURCE]), patch.object(a,'assert_ci_evidence',return_value='d'*64), patch.object(github,'api',side_effect=[[],ref]) as invoked:
            self.assertTrue(a.guard(plan,github,Path('verified-CHECK.json')))
            self.assertIn('sha='+SOURCE,invoked.call_args.args)
        with patch.object(a,'git',return_value=SOURCE), patch.object(github,'main',return_value=SOURCE), patch.object(github,'releases',return_value=[release()]), patch.object(github,'tag_source',return_value=OLD), patch.object(a,'assert_ci_evidence',side_effect=a.u.UpdateError('missing real integration')), patch.object(github,'api') as invoked, self.assertRaises(a.u.UpdateError):
            a.guard(plan,github,Path('bad-CHECK.json'))
        invoked.assert_not_called()


class NativeChangedPublicationTests(unittest.TestCase):
    def test_real_powershell_exact_asset_digests_and_source_tag_guards(self):
        script = "require('./scripts/github-auto-update/publication.test.cjs').main([['absent',true],['asset-wrong-digest',false],['asset-missing-digest',false],['source-mismatch',false]]).catch(e=>{console.error(e);process.exitCode=1})"
        value = subprocess.run(['node','-e',script],cwd=a.ROOT,timeout=300,capture_output=True)
        self.assertEqual(value.returncode,0,(value.stdout+value.stderr).decode(errors='replace')[-6000:])
        print(value.stdout.decode(errors='replace')[-1600:])


if __name__ == '__main__':
    unit_only = '--unit-only' in sys.argv
    if unit_only: sys.argv.remove('--unit-only')
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ResolverTests)
    if not unit_only: suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(NativeChangedPublicationTests))
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if outcome.wasSuccessful() else 1)
