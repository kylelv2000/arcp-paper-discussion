"""正式发表和公开页面的权限回归测试，仅使用临时数据库。"""
import re
import secrets
import unittest
from datetime import date, datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch

from arcp import create_app
from arcp.bootstrap import ensure_database
from arcp.config import Config
from arcp.extensions import db
from arcp.models import Member, MemberGrant, Publication, User

ADD = '/publications/add'
MANAGE = '/publications/manage'


class PublicationAccessTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class TestConfig(Config):
            TESTING = True
            MAIL_SUPPRESS_SEND = True
            SECRET_KEY = 'test-session-only'
            SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp.name}/test.db'
            PAPER_UPLOAD_FOLDER = tmp.name

        with patch('arcp.init_scheduler'):
            self.app = create_app(TestConfig)
        self.admin = self.app.test_client()
        self.guest = self.app.test_client()
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
            admin = User(username='test-admin', is_admin=True, password_hash='unused')
            db.session.add_all([admin, Member(id=1, name='Alice Example'), Member(id=2, name='Bob Example')])
            db.session.commit()
            with self.admin.session_transaction() as session:
                session['_user_id'] = str(admin.id)
                session['_fresh'] = True
            self.seed_count = Publication.query.count()
        self.owner = self.member_client(1)
        self.peer = self.member_client(2)
        self.fields = dict(
            title='An Example of SMT Scheduling', year=str(date.today().year), venue='SAT',
            authors='Alice Example, Bob Example, Feifei Ma', topic='SAT 与 SMT',
            url='10.9999/arcp.example', code='',
        )

    def member_client(self, member_id):
        client = self.app.test_client()
        digest = secrets.token_hex(32)
        expires = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
        with self.app.app_context():
            db.session.add(MemberGrant(member_id=member_id, digest=digest, expires_at=expires))
            db.session.commit()
        with client.session_transaction() as session:
            session['grant'] = digest
        return client

    def post(self, client, target, fields=None, page='/join'):
        response = client.get(page)
        self.assertEqual(response.status_code, 200)
        token = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.text)
        self.assertIsNotNone(token, page)
        return client.post(target, data={'csrf_token': token[1], **(fields or {})})

    def publish(self):
        self.post(self.admin, ADD, self.fields, page=ADD)
        with self.app.app_context():
            item = Publication.query.filter_by(title=self.fields['title']).one()
            self.assertIsNone(item.owner_id)
            # 模拟升级前由组员提交的记录。公开编辑不得变更旧记录的归属。
            item.owner_id = 1
            db.session.commit()
            self.assertTrue(item.visible)
            self.item_id = item.id
            self.path = f'/publications/{item.id}'

    def assert_item(self, *, title=None, visible=True, owner_id=1):
        with self.app.app_context():
            self.assertEqual(Publication.query.count(), self.seed_count + 1)
            item = db.session.get(Publication, self.item_id)
            self.assertEqual(item.title, title or self.fields['title'])
            self.assertEqual(item.owner_id, owner_id)
            self.assertEqual(item.visible, visible)

    def assert_public(self, title, expected=True):
        for page in ('/', '/about'):
            response = self.guest.get(page)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(title in response.text, expected and page == '/about', page)

    def test_visible_entries_have_direct_edit_links_and_no_guest_management(self):
        self.publish()
        for client in (self.guest, self.peer, self.owner, self.admin):
            page = client.get('/about').text
            self.assertNotIn('data-entry=', page)
            self.assertEqual(f'href="{self.path}/edit"' in page, client is not self.guest)
            self.assertEqual(page.count('>编辑发表</a>'), 0 if client is self.guest else self.seed_count + 1)
            self.assertEqual(ADD in page, client is self.admin)
            self.assertEqual(MANAGE in page, client is self.admin)

    def test_members_can_edit_visible_records_without_ownership_change(self):
        self.publish()
        self.assert_public(self.fields['title'])
        edit = self.path + '/edit'
        self.assertEqual(self.guest.get(edit).status_code, 403)
        revised = dict(self.fields, title='Visitor update')
        self.assertEqual(self.post(self.guest, edit, revised).status_code, 403)
        self.assert_item()
        for client, title in ((self.peer, 'Member update'),
                              (self.owner, 'Revised SMT Scheduling')):
            revised = dict(self.fields, title=title)
            self.assertNotIn(MANAGE, client.get(edit).text)
            response = self.post(client, edit, revised, page=edit)
            self.assertEqual(response.location, f'/about#work-{self.item_id}')
            self.assert_item(title=title)
            self.assert_public(title)
            self.assert_public(self.fields['title'], False)

    def test_only_admin_can_add_and_manage_even_with_valid_csrf(self):
        for client in (self.guest, self.owner, self.peer):
            for path in (MANAGE, ADD):
                self.assertEqual(client.get(path).status_code, 403)
            self.assertEqual(self.post(client, ADD, self.fields).status_code, 403)
        self.assertEqual(self.admin.post(ADD, data=self.fields).status_code, 400)
        with self.app.app_context():
            self.assertEqual(Publication.query.count(), self.seed_count)
        self.publish()
        for client in (self.guest, self.owner):
            response = client.post(self.path + '/edit', data=dict(self.fields, title='Changed'))
            self.assertEqual(response.status_code, 400)
        self.assert_item()

    def test_identity_and_visibility_are_assigned_by_server(self):
        for forged in ({'owner_id': '2'}, {'visible': '0'}):
            self.assertEqual(self.post(self.admin, ADD, dict(self.fields, **forged)).status_code, 403)
            with self.app.app_context():
                self.assertEqual(Publication.query.count(), self.seed_count)
        self.publish()
        for forged in ({'owner_id': '2'}, {'visible': '0'}, {'source': 'changed'}, {'restore': '1'}):
            response = self.post(self.owner, self.path + '/edit', dict(self.fields, title='Changed', **forged))
            self.assertEqual(response.status_code, 403)
            self.assert_item()

    def test_invalid_fields_do_not_overwrite_published_item(self):
        self.publish()
        for invalid in ({'authors': 'Alice Example, Feifei Mao'}, {'code': 'javascript:alert(1)'}):
            self.post(self.owner, self.path + '/edit', dict(self.fields, title='Changed', **invalid))
            self.assert_item()
        self.assert_public(self.fields['title'])

    def test_initial_publications_can_be_edited_and_restored_by_admin(self):
        with self.app.app_context():
            seed = Publication.query.filter_by(owner_id=None).first()
            seed_id, original, source = seed.id, seed.public_fields(), seed.source
            path = f'/publications/{seed_id}/edit'
        self.assertEqual(self.owner.get(path).status_code, 200)
        response = self.post(self.owner, path, dict(self.fields, edit_version='1'), page=path)
        self.assertEqual(response.location, f'/about#work-{seed_id}')
        self.assertNotIn('edit-history', self.owner.get(path).text)
        self.assertIn('edit-history', self.admin.get(path).text)
        self.post(self.peer, path, dict(self.fields, title='Stale title', edit_version='1'), page=path)
        self.assert_public('Stale title', False)
        self.assert_public(self.fields['title'])
        self.assertEqual(self.post(self.owner, path, dict(restore='1')).status_code, 403)
        self.assertEqual(self.post(self.admin, path, dict(restore='1', edit_version='2')).status_code, 302)
        with self.app.app_context():
            seed = db.session.get(Publication, seed_id)
            self.assertEqual(seed.public_fields(), original)
            self.assertEqual(seed.source, source)
            self.assertIsNone(seed.owner_id)
            self.assertEqual(Publication.query.count(), self.seed_count)

    def test_restore_legacy_publication_keeps_code_link_without_status(self):
        with self.app.app_context():
            paper = Publication.query.filter_by(code='https://github.com/ejie22/SOLID').one()
            original = paper.public_fields()
            self.assertNotIn('code_status', original)
            paper.edit_history = [dict(version=1, saved_at='2026-12-01 10:00',
                                       values=dict(original, code_status='旧仓库提示'))]
            paper.code = ''
            db.session.commit()
            path = f'/publications/{paper.id}/edit'
            version = str(paper.edit_version)
        response = self.post(self.admin, path, dict(restore='1', edit_version=version))
        self.assertEqual(response.status_code, 302)
        page = self.guest.get('/about').text
        self.assertIn(original['code'], page)
        self.assertNotIn('旧仓库提示', page)

    def test_edit_history_is_bounded_and_keeps_first_version(self):
        self.publish()
        for index in range(13):
            self.post(self.owner, self.path + '/edit', dict(self.fields, title=f'Revision {index}'))
        with self.app.app_context():
            history = db.session.get(Publication, self.item_id).edit_history
            self.assertEqual(len(history), 10)
            self.assertEqual(history[0]['values']['title'], 'Revision 11')
            self.assertEqual(history[-1]['values']['title'], self.fields['title'])

    def test_only_admin_can_hide_and_restore(self):
        self.publish()
        for action, visible in (('/hide', True), ('/restore', False)):
            target = self.path + action
            for client in (self.guest, self.peer, self.owner):
                self.post(client, target)
                self.assert_item(visible=visible)
            self.admin.get(target)
            self.assertEqual(self.admin.post(target).status_code, 400)
            self.assert_item(visible=visible)
            self.post(self.admin, target, page=MANAGE)
            self.assert_item(visible=not visible)
            self.assert_public(self.fields['title'], not visible)

    def test_hidden_item_cannot_be_edited_or_reposted_under_new_title(self):
        self.publish()
        self.post(self.admin, self.path + '/hide', page=MANAGE)
        self.assert_item(visible=False)
        edit = self.path + '/edit'
        for client in (self.owner, self.peer):
            self.assertEqual(client.get(edit).status_code, 404)
            self.assertEqual(self.post(client, edit, dict(self.fields, title='Changed')).status_code, 404)
            self.assert_item(visible=False)
        self.post(self.admin, ADD, dict(self.fields, title='Replacement',
                                       url='https://doi.org/10.9999/ARCP.EXAMPLE'), page=ADD)
        self.assert_item(visible=False)
        self.assert_public('Replacement', False)

    def test_reused_member_name_does_not_transfer_ownership(self):
        self.publish()
        self.post(self.admin, '/admin/member/delete/1')
        self.assert_item(owner_id=None)
        self.post(self.admin, '/admin/member/add', dict(name='Alice Example', grade='2'))
        with self.app.app_context():
            new_id = Member.query.filter_by(name='Alice Example').one().id
        ensure_database(self.app)
        replacement = self.member_client(new_id)
        edit = self.path + '/edit'
        self.assertEqual(self.post(self.owner, edit, self.fields).status_code, 403)
        self.post(replacement, edit, dict(self.fields, title='Changed'))
        self.assert_item(title='Changed', owner_id=None)

    def test_hidden_seed_stays_hidden_after_initialization(self):
        with self.app.app_context():
            seed = Publication.query.filter_by(owner_id=None).first()
            self.assertIsNotNone(seed)
            item_id, title = seed.id, seed.title
        self.post(self.admin, f'/publications/{item_id}/hide', page=MANAGE)
        ensure_database(self.app)
        with self.app.app_context():
            self.assertEqual(Publication.query.count(), self.seed_count)
            self.assertFalse(db.session.get(Publication, item_id).visible)
        self.assert_public(title, False)
