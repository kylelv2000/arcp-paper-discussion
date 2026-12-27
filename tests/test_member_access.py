"""专属链接及跨成员数据隔离。运行 .venv/bin/python -m unittest discover -s tests"""
import hashlib
import re
import unittest
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlalchemy.exc import SQLAlchemyError

from arcp import create_app
from arcp.bootstrap import ensure_database
from arcp.config import Config
from arcp.extensions import db, mail
from arcp.models import Member, MemberGrant, MemberSignIn, Paper, ReimbursementItem, User


class MemberAccessTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.today = date.today()

        class TestConfig(Config):
            TESTING = True
            MAIL_SUPPRESS_SEND = True
            MEMBER_LOGIN_ORIGIN = 'https://group.example.test'
            SECRET_KEY = 'test-session-only'
            SQLALCHEMY_DATABASE_URI = f'sqlite:///{tmp.name}/test.db'
            PAPER_UPLOAD_FOLDER = str(Path(tmp.name) / 'papers')

        with patch('arcp.init_scheduler'):
            self.app = create_app(TestConfig)
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
            admin = User(username='test-admin', is_admin=True)
            admin.set_password('test-password')
            db.session.add_all([
                admin,
                Member(id=1, name='测试甲', email='member1@example.test'),
                Member(id=2, name='测试乙', email='member2@example.test'),
            ])
            db.session.flush()
            db.session.add_all([
                Paper(id=1, owner_id=1, presenter='测试甲', date=self.today, title='Paper A'),
                Paper(id=2, owner_id=2, presenter='测试乙', date=self.today, title='Paper B'),
                Paper(id=3, owner_id=None, presenter='测试甲', date=self.today, title='Unbound'),
            ])
            db.session.commit()
        self.admin = self.app.test_client()
        self.guest = self.app.test_client()
        response = self.post(self.admin, '/admin/login', '/admin/login',
                             username='test-admin', password='test-password')
        self.assertEqual(response.location, '/admin')

    def post(self, client, page, target, **fields):
        response = client.get(page)
        self.assertEqual(response.status_code, 200)
        token = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.text)
        self.assertIsNotNone(token, page)
        if (page == '/me' and target == '/me/profile') or target.startswith('/admin/member/edit/'):
            if 'profile_version' not in fields:
                form = response.text.split(f'action="{target}"', 1)[1].split('</form>', 1)[0]
                fields['profile_version'] = re.search(r'name="profile_version" value="(\w+)"', form)[1]
        return client.post(target, data={'csrf_token': token[1], **fields})

    def issue(self, member_id=1):
        response = self.post(self.admin, '/admin', f'/admin/member/{member_id}/link')
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers['Cache-Control'])
        link = re.search(r'id="grant-url"[^>]+value="/join#([^"]+)"', response.text)
        self.assertIsNotNone(link)
        return link[1]

    def join(self, token):
        client = self.app.test_client()
        response = self.post(client, '/join', '/join', token=token)
        self.assertEqual(response.location, '/me')
        self.assertEqual(client.get('/me').status_code, 200)
        return client

    def assert_invalid(self, client, token):
        self.assertEqual(client.get('/me').location, '/')
        self.assertEqual(self.post(self.guest, '/join', '/join', token=token).status_code, 403)

    def test_grants_require_admin_and_csrf(self):
        url = '/admin/member/1/link'
        self.assertEqual(self.admin.post(url).status_code, 400)
        self.assertEqual(self.post(self.guest, '/join', url).status_code, 403)
        token = self.issue()
        with self.app.app_context():
            stored = db.session.get(MemberGrant, 1)
            self.assertEqual(stored.digest, hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(self.guest.post('/join', data={'token': token}).status_code, 400)
        member = self.join(token)
        self.assertEqual(self.post(member, '/join', url).status_code, 403)
        self.assertEqual(self.post(member, '/join', '/admin/member/2/revoke').status_code, 403)

    def test_reissue_and_revoke_invalidate_existing_sessions(self):
        first = self.issue()
        member = self.join(first)
        second = self.issue()
        self.assert_invalid(member, first)
        member = self.join(second)
        self.assertEqual(self.post(self.admin, '/admin', '/admin/member/1/revoke').status_code, 302)
        self.assert_invalid(member, second)

    def test_archived_grant_does_not_revive_on_restore(self):
        token = self.issue()
        member = self.join(token)
        self.assertEqual(self.post(self.admin, '/admin', '/admin/member/archive/1').status_code, 302)
        self.assert_invalid(member, token)
        self.assertEqual(self.post(self.admin, '/admin', '/admin/member/1/link').status_code, 404)
        self.assertEqual(self.post(self.admin, '/admin', '/admin/member/unarchive/1').status_code, 302)
        self.assert_invalid(member, token)

    def test_expired_grant(self):
        token = self.issue()
        member = self.join(token)
        with self.app.app_context():
            db.session.get(MemberGrant, 1).expires_at = datetime.utcnow() - timedelta(minutes=1)
            db.session.commit()
        self.assert_invalid(member, token)

    def test_guest_can_find_login_but_cannot_edit_schedule(self):
        self.assertIn('href="/join"', self.guest.get('/').text)
        self.assertIn('专属链接', self.guest.get('/join').text)
        page = '/paper/edit/1'
        self.assertEqual(self.guest.get(page).status_code, 403)
        self.assertEqual(self.post(self.guest, '/join', page, title='Changed').status_code, 403)
        self.assertIn('Paper A', self.guest.get('/').text)

    def test_member_can_reschedule_without_changing_ownership(self):
        member = self.join(self.issue(2))
        page = '/paper/edit/1'
        next_week = self.today + timedelta(weeks=1)
        last_week = self.today - timedelta(weeks=1)
        for day, location in ((last_week, '/archive'), (next_week, '/')):
            form = member.get(page)
            self.assertEqual(form.status_code, 200)
            self.assertIn('name="date"', form.text)
            for field in ('presenter', 'owner_id', 'pdf_file', 'remove_pdf'):
                self.assertNotIn(f'name="{field}"', form.text)
            self.assertNotIn('member1@example.test', form.text)
            self.assertNotIn('测试乙', form.text)
            response = self.post(member, page, page, title='Revised', date=day.isoformat(),
                                 category='SAT 与 SMT')
            self.assertEqual(response.location, location + '#paper-1')
            self.assertIn('Revised', member.get(location).text)
            for fields in ({'presenter': '测试乙'}, {'owner_id': '2'}, {'member_id': '2'},
                           {'remove_pdf': '1'}, {'pdf_file': (BytesIO(b'%PDF-1.7'), 'paper.pdf')}):
                self.assertEqual(self.post(member, page, page, title='Invalid', **fields).status_code, 403)
            with self.app.app_context():
                papers = Paper.query.order_by(Paper.id).all()
                self.assertEqual([p.title for p in papers], ['Revised', 'Paper B', 'Unbound'])
                self.assertEqual((papers[0].owner_id, papers[0].presenter, papers[0].date,
                                  papers[0].category), (1, '测试甲', day, 'SAT 与 SMT'))

    def test_public_edit_requires_csrf_and_valid_date(self):
        member = self.join(self.issue())
        page = '/paper/edit/1'
        self.assertEqual(member.post(page, data={'title': 'Invalid'}).status_code, 400)
        for day in ('', '2000-02-31', '0001-01-01', 'not a date'):
            self.post(member, page, page, date=day, title='Invalid')
        self.assertEqual(member.get('/paper/edit/99').status_code, 404)
        with self.app.app_context():
            self.assertEqual(db.session.get(Paper, 1).title, 'Paper A')
            self.assertEqual(Paper.query.count(), 3)

    def test_public_edit_blocks_stale_form_and_allows_admin_recovery(self):
        member = self.join(self.issue())
        page = '/paper/edit/1'
        original = member.get(page).text
        self.assertIn('name="edit_version" value="1"', original)
        self.post(member, page, page, title='First change', edit_version='1', category='SAT 与 SMT')
        self.post(member, page, page, title='Stale change', edit_version='1')
        self.assertNotIn('edit-history', member.get(page).text)
        self.assertIn('First change', member.get(page).text)
        self.assertEqual(self.post(member, page, page, restore='1').status_code, 403)
        self.assertIn('edit-history', self.admin.get(page).text)
        response = self.post(self.admin, page, page, restore='1', edit_version='2')
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            record = db.session.get(Paper, 1)
            self.assertEqual((record.title, record.category), ('Paper A', '其他'))
            self.assertEqual(record.edit_version, 3)
            self.assertEqual(set(record.edit_history[0]['values']), {'title', 'date', 'category'})

    def test_paper_category_and_legacy_form(self):
        member = self.join(self.issue())
        page = '/paper/edit/1'
        with self.app.app_context():
            self.assertEqual(db.session.get(Paper, 1).category, '其他')
        self.assertIn('name="category"', member.get(page).text)
        self.post(member, page, page, title='Classified', category='SAT 与 SMT')
        self.post(member, page, page, title='Legacy edit')
        with self.app.app_context():
            paper = db.session.get(Paper, 1)
            self.assertEqual((paper.title, paper.category), ('Legacy edit', 'SAT 与 SMT'))
        self.post(member, page, page, title='Invalid', category='未定义类别')
        with self.app.app_context():
            paper = db.session.get(Paper, 1)
            self.assertEqual((paper.title, paper.category), ('Legacy edit', 'SAT 与 SMT'))

    def test_guest_and_member_cannot_create_delete_or_bulk_reschedule(self):
        member = self.join(self.issue())
        for client in (self.guest, member):
            self.assertEqual(client.get('/paper/add').status_code, 403)
            for action in ('/paper/add', '/paper/delete/1', '/papers/new_round', '/papers/shift/forward'):
                response = self.post(client, '/join', action, date=self.today.isoformat(),
                                     title='Extra', presenter='测试甲')
                self.assertIn(response.status_code, (302, 403))
            with self.app.app_context():
                self.assertEqual(Paper.query.count(), 3)
                self.assertEqual(db.session.get(Paper, 1).date, self.today)
                self.assertIsNone(Paper.query.filter_by(title='Extra').first())

    def test_admin_schedules_talk_with_or_without_category(self):
        page = '/paper/add'
        fields = dict(date=(self.today + timedelta(weeks=1)).isoformat(), presenter='测试甲')
        self.post(self.admin, page, page, title='Legacy schedule', **fields)
        fields['date'] = (self.today + timedelta(weeks=2)).isoformat()
        self.post(self.admin, page, page, title='Classified', category='SAT 与 SMT', **fields)
        self.post(self.admin, page, page, title='Invalid', category='未定义类别', **fields)
        with self.app.app_context():
            self.assertEqual(Paper.query.filter_by(title='Legacy schedule').one().category, '其他')
            self.assertEqual(Paper.query.filter_by(title='Classified').one().category, 'SAT 与 SMT')
            self.assertIsNone(Paper.query.filter_by(title='Invalid').first())

    def test_clashing_week_rejects_add_edit_and_restore_without_partial_changes(self):
        monday = self.today + timedelta(days=7 - self.today.weekday())
        sunday = monday + timedelta(days=6)
        add = '/paper/add'
        member = self.join(self.issue())
        edit = '/paper/edit/1'
        self.post(self.admin, add, add, presenter='测试甲', date=monday.isoformat(), title='Booked')
        rejected = self.post(self.admin, add, add, presenter='测试乙', date=sunday.isoformat(), title='Extra')
        self.assertIn('每周只能安排一篇', rejected.text)
        rejected = self.post(member, edit, edit, date=sunday.isoformat(), title='Changed')
        self.assertIn('每周只能安排一篇', rejected.text)
        with self.app.app_context():
            self.assertEqual(Paper.query.count(), 4)
            paper = db.session.get(Paper, 1)
            self.assertEqual((paper.date, paper.title, paper.edit_version), (self.today, 'Paper A', 1))
        self.post(member, edit, edit, date=(monday + timedelta(weeks=1)).isoformat())
        rejected = self.post(self.admin, edit, edit, restore='1')
        self.assertIn('每周只能安排一篇', rejected.text)
        with self.app.app_context():
            self.assertEqual(db.session.get(Paper, 1).date, monday + timedelta(weeks=1))

    def test_pdf_edit_and_failed_commit_preserve_existing_file(self):
        member = self.join(self.issue())
        page = '/paper/edit/1'
        pdf = b'%PDF-1.7\noriginal'
        response = self.post(member, page, page, title='A', pdf_file=(BytesIO(pdf), 'one.pdf'))
        self.assertEqual(response.location, '/#paper-1')
        self.assertEqual(self.post(member, page, page, remove_pdf='1').status_code, 403)
        with patch.object(db.session, 'commit', side_effect=SQLAlchemyError()):
            failed = self.post(member, page, page, title='B',
                               pdf_file=(BytesIO(b'%PDF-1.7\nother'), 'two.pdf'))
            self.assertIn('保存失败', failed.text)
            with self.assertRaises(SQLAlchemyError):
                self.post(self.admin, '/', '/paper/delete/1')
        self.assertEqual(len(list(Path(self.app.config['PAPER_UPLOAD_FOLDER']).glob('*.pdf'))), 1)
        with self.guest.get('/paper/1/pdf') as public_pdf:
            self.assertEqual(public_pdf.data, pdf)
        self.assertEqual(self.post(self.admin, '/', '/paper/delete/1').status_code, 302)
        self.assertFalse(list(Path(self.app.config['PAPER_UPLOAD_FOLDER']).glob('*.pdf')))

    def test_profile_only_accepts_own_topic_and_homepage(self):
        member = self.join(self.issue())
        url = '/me/profile'
        form = self.guest.get('/about').text
        self.assertNotIn('编辑我的资料', form)
        self.assertEqual(member.post(url, data={'topic': 'No CSRF'}).status_code, 400)
        for client in (self.guest, self.admin):
            self.assertEqual(self.post(client, '/join', url, topic='Changed').status_code, 403)
        for field in ('member_id', 'owner_id', 'is_public', 'grade', 'name', 'email', 'avatar'):
            self.assertEqual(self.post(member, '/me', url, **{field: '2'}).status_code, 403)
        saved = self.post(member, '/me', url, topic='自动推理', homepage='https://example.org/home')
        self.assertEqual(saved.location, '/me#profile')
        self.assertNotIn('自动推理', self.guest.get('/about').text)
        self.post(member, '/me', url, topic='不保存', homepage='javascript:alert(1)')
        self.post(member, '/me', url, topic='A' * 101)
        with self.app.app_context():
            me = db.session.get(Member, 1)
            self.assertEqual((me.topic, me.homepage), ('自动推理', 'https://example.org/home'))
            self.assertEqual(db.session.get(Member, 2).topic, '')
            self.assertFalse(me.is_public)
            me.is_public = True
            db.session.commit()
        self.assertIn('自动推理', self.guest.get('/about').text)
        self.post(member, '/me', url, topic='', homepage='')
        about = self.guest.get('/about').text
        for removed in ('自动推理', 'https://example.org/home', '研究主题待补充', '首次分享待定'):
            self.assertNotIn(removed, about)
        self.assertIn('href="/#paper-1"', about)
        self.post(self.admin, '/admin', '/admin/member/1/revoke')
        self.assertEqual(self.post(member, '/join', url, topic='Expired').status_code, 403)

    def test_member_and_admin_reject_stale_profiles(self):
        member = self.join(self.issue())
        edit = '/admin/member/edit/1'
        old = self.admin.get('/admin/internal').text.split(f'action="{edit}"', 1)[1]
        version = re.search(r'name="profile_version" value="(\w+)"', old)[1]
        self.post(member, '/me', '/me/profile', topic='新主题', homepage='https://example.org/new')
        self.post(self.admin, '/admin/internal', edit, profile_version=version, name='测试甲',
                  grade='3', email='old@example.test', topic='', homepage='')
        self.assertIn('本次修改未保存', self.admin.get('/admin/internal').text)
        current = member.get('/me').text
        self.assertIn('https://example.org/new', current)
        version = re.search(r'name="profile_version" value="(\w+)"', current)[1]
        self.post(self.admin, '/admin/internal', edit, name='测试甲', grade='3',
                  email='member1@example.test', topic='管理员更新')
        self.post(member, '/me', '/me/profile', profile_version=version, topic='旧主题')
        self.assertIn('本次修改未保存', member.get('/me').text)
        with self.app.app_context():
            saved = db.session.get(Member, 1)
            self.assertEqual((saved.grade, saved.topic, saved.homepage),
                             (3, '管理员更新', 'https://example.org/new'))

    def test_record_links_follow_member_ids_not_reused_names(self):
        with self.app.app_context():
            old = db.session.get(Member, 1)
            old.name, old.is_public = '新姓名', True
            db.session.add(Member(name='测试甲', is_public=True))
            for paper in Paper.query.all():
                paper.date = self.today - timedelta(weeks=paper.id)
            db.session.commit()
        cards = self.guest.get('/about').text.split('class="people">')[1].split('</div>\n<section')[0]
        self.assertEqual(cards.count('讲解记录'), 1)
        self.assertIn('/archive?member_id=1#records', cards)
        self.assertNotIn('查看排期', cards)
        archive = self.guest.get('/archive?member_id=1').text
        self.assertIn('value="member-1" selected>新姓名', archive)
        self.assertEqual(archive.count('data-speaker-key="member-1"'), 1)
        self.assertIn('data-speaker-key="name-测试甲"', archive)
        self.assertNotIn('data-speaker-key="member-2"', archive)
        self.assertIn('data-speaker="测试甲"', archive)
        self.post(self.admin, '/admin', '/admin/member/archive/1')
        self.assertNotIn('member-1', self.guest.get('/archive?member_id=1').text)
        self.assertNotIn('讲解记录', self.guest.get('/about').text)

    def test_admin_distinguishes_original_speaker_and_new_member_with_same_name(self):
        with self.app.app_context():
            db.session.get(Member, 1).name = '现在的姓名'
            db.session.commit()
            db.session.add(Member(id=3, name='测试甲', grade=2))
            db.session.commit()
        path = '/paper/edit/1'
        self.assertIn('value="1" selected>现在的姓名', self.admin.get(path).text)
        self.post(self.admin, path, path, presenter_id='1', title='Retitled')
        unbound = '/paper/edit/3'
        self.assertIn('value="keep" selected>测试甲', self.admin.get(unbound).text)
        self.post(self.admin, unbound, unbound, presenter_id='keep', title='Retitled, unbound')
        with self.app.app_context():
            paper = db.session.get(Paper, 1)
            self.assertEqual((paper.owner_id, paper.presenter, paper.title), (1, '测试甲', 'Retitled'))
            self.assertIsNone(db.session.get(Paper, 3).owner_id)
        self.post(self.admin, unbound, unbound, presenter_id='3')
        with self.app.app_context():
            self.assertEqual(db.session.get(Paper, 3).owner_id, 3)

    def test_admin_settings_deny_other_roles(self):
        member = self.join(self.issue())
        for client in (self.guest, member):
            for view in ('/admin', '/admin/internal', '/admin/internal?panel=links'):
                self.assertIn(client.get(view).status_code, (302, 401, 403))
            for kind in ('category', 'topic', 'links'):
                response = self.post(client, '/join', f'/admin/internal/{kind}',
                                     action='add', name='Unauthorized', url='https://example.org')
                self.assertIn(response.status_code, (302, 401, 403))
        self.assertNotIn('Unauthorized', self.guest.get('/about').text)

    def test_admin_controls_cards_and_grades_without_exposing_email(self):
        form = self.admin.get('/admin/internal').text.split('action="/admin/member/add"', 1)[1].split('</form>', 1)[0]
        self.assertIn('name="is_public" value="1" checked', form)
        self.post(self.admin, '/admin', '/admin/member/add', name='隐藏组员', grade='4',
                  email='hidden@example.test', profile_form='1')
        self.assertNotIn('隐藏组员', self.guest.get('/about').text)
        fields = dict(name='测试甲', grade='3', profile_form='1', is_public='1',
                      topic='逻辑和推理', homepage='https://square16.org/zh/', email='private@example.test')
        self.post(self.admin, '/admin/internal', '/admin/member/edit/1', **fields)
        about = self.guest.get('/about').text
        self.assertIn('逻辑和推理', about)
        self.assertNotIn('private@example.test', about)
        self.assertNotIn('测试乙', about)
        self.assertIn('3年级', about)
        # 同名但未绑定的安排不继承年级。
        home = self.guest.get('/').text
        self.assertEqual(home.count('3年级'), 1)
        self.assertNotIn('private@example.test', home)
        self.post(self.admin, '/admin', '/admin/member/archive/1')
        self.assertNotIn('逻辑和推理', self.guest.get('/about').text)
        self.assertNotIn('3年级', self.guest.get('/').text)
        self.assertIn('Paper A', self.guest.get('/').text)
        self.post(self.admin, '/admin', '/admin/member/unarchive/1')
        self.assertIn('逻辑和推理', self.guest.get('/about').text)
        fields.pop('is_public')
        self.post(self.admin, '/admin/internal', '/admin/member/edit/1', **fields)
        self.assertNotIn('逻辑和推理', self.guest.get('/about').text)
        self.assertNotIn('3年级', self.guest.get('/').text)

    def test_public_member_links_are_validated_and_require_admin(self):
        fields = dict(name='新同学', grade='4', profile_form='1', is_public='1')
        url = '/admin/member/add'
        self.assertEqual(self.post(self.guest, '/join', url, **fields).location.split('?')[0], '/admin/login')
        self.post(self.admin, '/admin', url, homepage='javascript:alert(1)', **fields)
        self.assertNotIn('新同学', self.guest.get('/about').text)
        self.post(self.admin, '/admin', url, homepage='https://example.org/me', **fields)
        self.assertIn('href="https://example.org/me"', self.guest.get('/about').text)

    def test_reused_name_cannot_inherit_private_records(self):
        member = self.join(self.issue())
        self.post(member, '/reimbursements', '/reimbursements/items/add',
                  amount='3', reimbursement_confirmed='1', content='original member only')
        self.post(self.admin, '/admin', '/admin/member/delete/1')
        self.post(self.admin, '/admin', '/admin/member/add', name='测试甲', grade='2')
        ensure_database(self.app)
        with self.app.app_context():
            new_id = Member.query.filter_by(name='测试甲').one().id
            self.assertIsNone(ReimbursementItem.query.one().owner_id)
            self.assertIsNone(db.session.get(Paper, 1).owner_id)
        self.assertEqual(member.get('/me').location, '/')
        new_member = self.join(self.issue(new_id))
        self.assertNotIn('original member only', new_member.get('/reimbursements').text)
        self.post(new_member, '/reimbursements', '/reimbursements/items/add',
                  amount='4', reimbursement_confirmed='1', content='new member only')
        claims = new_member.get('/reimbursements').text
        self.assertIn('new member only', claims)
        self.assertNotIn('original member only', claims)
        with self.app.app_context():
            self.assertEqual(ReimbursementItem.query.count(), 2)
            self.assertIsNone(ReimbursementItem.query.filter_by(content='original member only').one().owner_id)
        self.assertNotIn('name="pdf_file"', new_member.get('/paper/edit/1').text)
        self.assertNotIn('/paper/edit/1', new_member.get('/me').text)

    def test_schedule_edit_links_require_login(self):
        for client in (self.guest, self.join(self.issue(1)), self.admin):
            home = client.get('/').text
            self.assertNotIn('data-entry=', home)
            self.assertEqual(home.count('href="/paper/edit/'), 0 if client is self.guest else 3)
            self.assertEqual('/paper/add' in home, client is self.admin)
            self.assertEqual('/paper/delete/' in home, client is self.admin)

    def test_member_link_never_redirects_to_add_or_external_page(self):
        token = self.issue()
        for destination in ('add', 'publications', 'https://example.test'):
            client = self.app.test_client()
            response = self.post(client, '/join', '/join', token=token, destination=destination)
            self.assertEqual(response.location, '/me')
            self.assertNotIn('/publications/add', client.get('/me').text)

    def test_legacy_same_day_talks_are_in_schedule_and_oracle(self):
        home = self.guest.get('/').text
        heading = home.split('class="section-heading schedule-heading">')[1].split('</div>')[0]
        self.assertIn('猜猜下次组会还开吗？', heading)
        self.assertNotIn('复制组会通知', home)
        self.assertNotIn('id="announcement"', home)
        self.assertIn('今日组会', home)
        result = self.guest.get('/oracle').get_json()
        self.assertEqual(result['date'], self.today.isoformat())
        self.assertEqual(result['presenters'], ['测试甲', '测试乙', '测试甲'])
        titles = re.findall(r'<p class="meeting-title">(.*?)</p>', home, re.S)
        self.assertEqual(len(titles), 3)
        for title, block in zip(('Paper A', 'Paper B', 'Unbound'), titles):
            self.assertIn(title, block)

    def test_reimbursements_are_private_and_bound_to_session_owner(self):
        first = self.join(self.issue(1))
        second = self.join(self.issue(2))
        page = '/reimbursements'
        add = page + '/items/add'
        payment = dict(amount='17.21', reimbursement_confirmed='1', content='private purchase')
        self.assertEqual(self.post(self.guest, '/join', add, **payment).status_code, 403)
        for fields in ({'owner_id': '2'}, {'member_name': '测试乙'}):
            self.assertEqual(self.post(first, page, add, **payment, **fields).status_code, 403)
        self.assertEqual(self.post(first, page, add, **payment).status_code, 302)
        with self.app.app_context():
            item = ReimbursementItem.query.one()
            self.assertEqual((item.owner_id, item.member_name), (1, '测试甲'))
            target = f'{page}/items/{item.id}'
        for client in (self.guest, second):
            response = client.get(page)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(payment['content'], response.text)
            self.assertNotIn(payment['amount'], response.text)
        for action in ('edit', 'delete'):
            response = self.post(second, page, f'{target}/{action}', **payment)
            self.assertIn(response.status_code, (403, 404))
        for client in (first, self.admin):
            self.assertIn(payment['content'], client.get(page).text)
        payment['content'] = 'updated purchase'
        self.assertEqual(self.post(first, page, target + '/edit', **payment).status_code, 302)
        self.assertIn(payment['content'], first.get(page).text)
        self.assertEqual(self.post(first, page, target + '/delete').status_code, 302)
        with self.app.app_context():
            self.assertEqual(ReimbursementItem.query.count(), 0)

    def test_public_pages_do_not_expose_private_directory(self):
        for path in ('/', '/about', '/oracle'):
            response = self.guest.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('@example.test', response.text)
            if path == '/about':
                self.assertNotIn('测试甲', response.text)

    def request_email(self, address='member1@example.test'):
        with patch('arcp.routes.access.mail_workers.submit', side_effect=lambda fn, *args: fn(*args)), \
                mail.record_messages() as messages:
            response = self.post(self.guest, '/join', '/join/email', email=address)
            self.assertEqual(response.location, '/join')
            self.assertIn('如邮箱已登记', self.guest.get('/join').text)
        return messages

    def email_token(self):
        messages = self.request_email('Member1@example.test')
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].recipients, ['member1@example.test'])
        return re.search(r'https://group\.example\.test/join#([\w-]{43})', messages[0].body)[1]

    def test_email_login_is_single_use_and_remember_is_optional(self):
        token = self.email_token()
        response = self.post(self.guest, '/join', '/join', token=token, remember='1')
        self.assertEqual(response.location, '/me')
        self.assertIn('Expires=', response.headers['Set-Cookie'])
        self.assertIn('Paper A', self.guest.get('/me').text)
        self.assertNotIn('Paper B', self.guest.get('/me').text)
        other = self.app.test_client()
        self.assertEqual(self.post(other, '/join', '/join', token=token).status_code, 403)
        self.assertIn('/admin/member/1/revoke', self.admin.get('/admin/internal').text)
        self.post(self.guest, '/me', '/leave')
        with self.app.app_context():
            self.assertLess(MemberSignIn.query.one().expires_at, datetime.utcnow())
        member = self.join(self.issue(2))
        with member.session_transaction() as s:
            self.assertFalse(s.permanent)

    def test_email_requires_unique_active_address_and_has_send_limits(self):
        self.assertEqual(self.guest.post('/join/email', data={}).status_code, 400)
        self.assertFalse(self.request_email('unknown@example.test'))
        with self.app.app_context():
            db.session.get(Member, 2).email = 'MEMBER1@example.test'
            db.session.commit()
        self.assertFalse(self.request_email())
        with self.app.app_context():
            db.session.get(Member, 2).archived = True
            db.session.commit()
        self.assertEqual(len(self.request_email()), 1)
        self.assertFalse(self.request_email())
        with self.app.app_context():
            now = datetime.utcnow()
            MemberSignIn.query.update(dict(requested_at=now - timedelta(minutes=10)))
            for i in range(5):
                db.session.add(MemberSignIn(member_id=1, digest=str(i), requested_at=now - timedelta(hours=1),
                                            expires_at=now - timedelta(minutes=45)))
            db.session.commit()
        self.assertFalse(self.request_email())

    def test_email_expiry_and_profile_changes_end_access(self):
        token = self.email_token()
        with self.app.app_context():
            MemberSignIn.query.one().expires_at = datetime.utcnow() - timedelta(seconds=1)
            db.session.commit()
        self.assertEqual(self.post(self.guest, '/join', '/join', token=token).status_code, 403)
        self.post(self.admin, '/admin', '/admin/member/1/revoke')
        member = self.join(self.email_token())
        self.post(self.admin, '/admin/internal', '/admin/member/edit/1', name='测试甲', grade='1',
                  email='updated@example.test')
        self.assertEqual(member.get('/me').location, '/')
        self.assertFalse(self.request_email())
