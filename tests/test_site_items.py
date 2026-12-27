"""后台分区和站点列表。所有修改均使用隔离数据库。"""
import re
import unittest
from datetime import date, timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from arcp import create_app
from arcp.bootstrap import ensure_database
from arcp.config import Config
from arcp.extensions import db
from arcp.models import Member, Paper, Publication, SiteItem, User


class AdminContentTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class Local(Config):
            TESTING = MAIL_SUPPRESS_SEND = True
            SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp.name}/test.db'
            PAPER_UPLOAD_FOLDER = tmp.name

        with patch('arcp.init_scheduler'):
            self.app = create_app(Local)
        self.admin = self.app.test_client()
        self.guest = self.app.test_client()
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
            user = User(username='test-admin', is_admin=True, password_hash='unused')
            member = Member(name='测试组员', grade=3, email='private@example.test')
            db.session.add_all([user, member])
            db.session.flush()
            self.past = date.today() - timedelta(days=28)
            db.session.add_all([
                Paper(date=self.past, title='Older talk', presenter=member.name,
                      owner_id=member.id, category='SAT 与 SMT'),
                Paper(date=date.today(), title='Today', presenter=member.name, owner_id=member.id),
            ])
            db.session.commit()
            with self.admin.session_transaction() as session:
                session['_user_id'] = str(user.id)
                session['_fresh'] = True
        self.token = re.search(r'name="csrf_token" value="([^"]+)"', self.admin.get('/admin').text)[1]

    def post(self, path, **fields):
        return self.admin.post(path, data=dict(csrf_token=self.token, **fields))

    def modify(self, kind, old_name, action, **fields):
        with self.app.app_context():
            item = SiteItem.query.filter_by(kind=kind, name=old_name).one()
            fields.update(id=item.id, edit_version=item.edit_version)
        response = self.post('/admin/internal/' + kind, action=action, **fields)
        self.assertEqual(response.location, '/admin/internal?panel=' + kind)

    def test_admin_sections_share_navigation_and_have_direct_edit_buttons(self):
        for url in ('/admin', '/publications/manage', '/admin/internal'):
            page = self.admin.get(url)
            self.assertEqual(page.status_code, 200)
            self.assertIn('class="admin-tabs"', page.text)
            for tab in ('论文安排', '论文发表', '内部信息'):
                self.assertIn(tab, page.text)
            self.assertNotIn('bootstrap', page.text)
            self.assertEqual('private@example.test' in page.text, url == '/admin/internal')
            self.assertIn('no-store', page.headers['Cache-Control'])
        for panel in ('members', 'links', 'topic', 'category', 'meeting', 'reimbursements', 'password'):
            self.assertIn(f'id="{panel}"', self.admin.get('/admin/internal?panel=' + panel).text)
        schedule = self.admin.get('/admin').text
        for index in (1, 2):
            self.assertIn(f'/paper/edit/{index}?manage=1', schedule)
        path = '/paper/edit/1?manage=1'
        self.assertIn('/admin#paper-1', self.admin.get(path).text)
        saved = self.post(path, presenter='测试组员', title='Updated')
        self.assertEqual(saved.location, '/admin#paper-1')
        self.assertIn('Updated', self.admin.get('/admin').text)
        publications = self.admin.get('/publications/manage').text
        self.assertIn('/publications/1/edit?manage=1', publications)
        self.assertIn('/publications/manage', self.admin.get('/publications/1/edit?manage=1').text)

    def test_links_are_validated_ordered_and_not_reseeded_when_empty(self):
        url = '/admin/internal/links'
        self.assertEqual(self.admin.post(url, data={'action': 'add'}).status_code, 400)
        for value in ('javascript:alert(1)', 'https://127.0.0.1/', 'http://example.org'):
            self.post(url, action='add', name='Invalid', url=value)
        self.post(url, action='add', name='Test', url='https://example.org')
        self.modify('links', 'Test', 'up')
        self.modify('links', 'Test', 'save', name='New link', url='https://example.org/path')
        body = self.guest.get('/about').text
        self.assertNotIn('Invalid', body)
        self.assertIn('https://example.org/path', body)
        self.assertLess(body.index('New link'), body.index('张健个人主页'))
        with self.app.app_context():
            names = SiteItem.names('links')
        for name in names:
            self.modify('links', name, 'delete')
        ensure_database(self.app)
        self.assertNotIn('友情链接', self.guest.get('/about').text)
        self.assertNotIn('#friends', self.guest.get('/').text)

    def test_category_rename_merge_and_restore_cover_snapshots(self):
        self.post('/paper/edit/1', presenter='测试组员', title='Revised')
        self.post('/admin/internal/category', action='add', name='新分类', tone='coral')
        self.modify('category', 'SAT 与 SMT', 'save', name='求解器', tone='pink')
        page = self.guest.get('/archive').text
        self.assertIn('data-category="求解器" data-tone="pink"', page)
        self.assertNotIn('SAT 与 SMT', page)
        self.assertIn('新分类', self.admin.get('/paper/add').text)
        self.modify('category', '求解器', 'delete')
        self.modify('category', '求解器', 'delete', replacement='神秘分类')
        self.modify('category', '求解器', 'delete', replacement='新分类')
        with self.app.app_context():
            paper = db.session.get(Paper, 1)
            self.assertEqual(paper.category, '新分类')
            self.assertEqual(paper.edit_history[0]['values']['category'], '新分类')
            self.assertEqual(paper.edit_version, 4)
        self.post('/paper/edit/1', presenter='测试组员', category='其他')
        self.post('/paper/edit/1', restore='1')
        self.post('/paper/edit/1', presenter='测试组员', category='SAT 与 SMT')
        self.modify('category', '其他', 'save', name='重命名')
        self.modify('category', '其他', 'delete', replacement='新分类')
        self.modify('category', '其他', 'save', name='其他', tone='unknown')
        ensure_database(self.app)
        with self.app.app_context():
            paper = db.session.get(Paper, 1)
            self.assertEqual((paper.title, paper.category), ('Older talk', '新分类'))
            self.assertIn('其他', SiteItem.names('category'))
            self.assertNotIn('SAT 与 SMT', SiteItem.names('category'))
            self.assertIn('SAT 与 SMT', SiteItem.names('topic'))

    def test_topic_changes_cover_hidden_publications_and_new_form_data(self):
        with self.app.app_context():
            pub = Publication.query.filter_by(topic='神经符号推理').first()
            pub.visible = False
            db.session.commit()
            ident = pub.id
        self.modify('topic', '神经符号推理', 'save', name='神经符号')
        self.post('/admin/internal/topic', action='add', name='推理算法')
        self.modify('topic', '神经符号', 'delete', replacement='推理算法')
        ensure_database(self.app)
        with self.app.app_context():
            hidden = db.session.get(Publication, ident)
            self.assertFalse(hidden.visible)
            self.assertEqual(hidden.topic, '推理算法')
        self.assertIn('data-topic="推理算法"', self.guest.get('/about').text)
        add = '/publications/add?manage=1'
        self.assertIn('value="推理算法"', self.admin.get(add).text)
        fields = dict(title='Demo', year=date.today().year, venue='Venue', authors='Feifei Ma',
                      url='10.9999/new')
        self.assertIn('请选择有效的研究方向', self.post(add, topic='神经符号推理', **fields).text)
        result = self.post(add, topic='推理算法', **fields)
        self.assertRegex(result.location, r'^/publications/manage#entry-\d+$')
        with self.app.app_context():
            self.assertEqual(Publication.query.filter_by(title='Demo').one().topic, '推理算法')

    def test_stale_content_forms_cannot_overwrite_another_edit(self):
        with self.app.app_context():
            item = SiteItem.ordered('topic').first()
            fields = dict(action='save', id=item.id, edit_version=item.edit_version)
        self.post('/admin/internal/topic', name='新方向', **fields)
        self.post('/admin/internal/topic', name='被覆盖', **fields)
        with self.app.app_context():
            self.assertIn('新方向', SiteItem.names('topic'))
            self.assertNotIn('被覆盖', SiteItem.names('topic'))

    def test_venue_colors_ignore_year_case_spacing_and_order(self):
        a = Publication(venue=' EMNLP ', year=2024)
        b = Publication(venue='ｅｍｎｌｐ', year=2026)
        self.assertEqual(a.venue_hue, b.venue_hue)
        for client, path in ((self.guest, '/about'), (self.admin, '/publications/manage')):
            hues = re.findall(r'--venue-hue: (\d+)">EMNLP \d+', client.get(path).text)
            self.assertGreater(len(hues), 1)
            self.assertEqual(set(hues), {str(a.venue_hue)})
