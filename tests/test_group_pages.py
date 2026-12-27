"""小组主页的公开展示与私人排期数据分开。"""
import gzip
import unittest
from datetime import date, timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from arcp import create_app
from arcp.categories import CATEGORIES
from arcp.config import Config
from arcp.extensions import db
from arcp.models import Paper
from arcp.publications import PUBLICATIONS, PUBLICATION_CATALOG


class GroupPagesTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        class Local(Config):
            TESTING = MAIL_SUPPRESS_SEND = True
            SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
            PAPER_UPLOAD_FOLDER = folder.name

        with patch('arcp.init_scheduler'):
            self.app = create_app(Local)
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
        self.client = self.app.test_client()

    def test_main_tabs_support_direct_loads_and_authenticated_pages_stay_separate(self):
        for path, endpoint in (('/', 'index'), ('/archive', 'archive'),
                               ('/about', 'about'), ('/reimbursements', 'reimbursements')):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(f'data-view="main.{endpoint}"', response.text)
                nav = response.text.split('class="tabs">')[1].split('</nav>')[0]
                self.assertNotIn('首页', nav)
                self.assertEqual(nav.count('<a '), 4)
                self.assertIn('href="/"', nav)
                self.assertIn('>讨论排班</a>', nav)
                self.assertEqual(nav.count('aria-current="page"'), 1)
                if path == '/':
                    self.assertIn('href="/" aria-current="page">讨论排班', nav)
                self.assertIn('type="module" src="/static/js/main.js"', response.text)
                self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertIn('class="claims-locked"', self.client.get('/reimbursements').text)
        for path in ('/admin/login', '/join'):
            self.assertNotIn('data-view=', self.client.get(path).text)

    def test_seminar_picture_is_on_schedule_and_about_starts_with_members(self):
        schedule = self.client.get('/').text
        meeting = schedule.split('class="next-meeting">')[1].split('</section>')[0]
        self.assertIn('/static/img/seminar.svg', meeting)
        self.assertIn('时间待定', meeting)
        about = self.client.get('/about').text
        self.assertNotIn('about-intro', about)
        self.assertNotIn('about-links', about)
        self.assertNotIn('/static/img/seminar.svg', about)
        self.assertIn('小组成员', about.split('<h1>')[1].split('</h1>')[0])
        self.assertNotIn('按首次公开排期排列，主题来自往期分享。', about)
        self.assertLess(about.index('id="people"'), about.index('id="publications"'))

    def test_official_publications_are_separate_from_shared_papers(self):
        with self.app.app_context():
            db.session.add(Paper(date=date.today() - timedelta(days=7),
                                 presenter='测试甲', title='Seminar only'))
            db.session.commit()
        page = self.client.get('/about').text
        self.assertNotIn('Seminar only', page)
        archive = self.client.get('/archive').text
        self.assertIn('Seminar only', archive)
        self.assertIn('class="history-strip"', archive)
        self.assertNotIn('https://doi.org/', archive)
        self.assertIn('id="publications"', page)
        links = [pub['url'] for pub in PUBLICATIONS]
        self.assertEqual(len(links), len(set(links)))
        for link in links:
            self.assertTrue(link.startswith(('https://doi.org/', 'https://neurips.cc/virtual/')))
            self.assertIn(link, page)
        home = self.client.get('/').text
        self.assertIn('未来史学派', home)
        self.assertIn('猜猜下次组会还开吗？', home)
        self.assertIn('id="schedule"', home)
        for removed in ('最近讨论', '近期发表', 'Seminar only', '/about#publications'):
            self.assertNotIn(removed, home)
        self.assertNotIn('收录马菲菲老师参与', page)
        self.assertNotIn('组会分享见', page)
        if date.today().weekday():
            self.assertIn('本周尚未结束', archive)

    def test_publications_require_professor_ma_and_appear_only_on_about(self):
        about = self.client.get('/about').text
        home = self.client.get('/').text
        eligible = []
        for paper in PUBLICATION_CATALOG:
            if {'Feifei Ma', '马菲菲'}.intersection(paper['authors']):
                eligible.append(paper)
                self.assertIn(paper['url'], about)
            else:
                self.assertNotIn(paper['url'], about)
            self.assertNotIn(paper['title'], home)
        self.assertEqual(about.count('<article class="work"'), len(eligible))

    def test_only_static_assets_are_cached_and_compressed(self):
        path = '/static/css/style.css'
        with patch('arcp.auto_update_grades') as update:
            plain = self.client.get(path)
            compressed = self.client.get(path, headers={'Accept-Encoding': 'gzip'})
            update.assert_not_called()
        with plain, compressed:
            self.assertNotIn('Content-Encoding', plain.headers)
            self.assertEqual(compressed.headers['Content-Encoding'], 'gzip')
            self.assertIn('Accept-Encoding', compressed.headers['Vary'])
            self.assertEqual(gzip.decompress(compressed.data), plain.data)
            self.assertTrue(compressed.cache_control.public)
            self.assertEqual(compressed.cache_control.max_age, 300)
            cached = self.client.get(path, headers={'If-None-Match': compressed.headers['ETag']})
            self.assertEqual(cached.status_code, 304)
            cached.close()
        page = self.client.get('/', headers={'Accept-Encoding': 'gzip'})
        self.assertTrue(page.cache_control.no_store)
        self.assertNotIn('Content-Encoding', page.headers)

    def test_chronicle_shows_each_paper_and_keeps_empty_weeks_separate(self):
        today = date.today()
        monday = today - timedelta(days=today.weekday() + 35)
        with self.app.app_context():
            db.session.add_all([
                Paper(date=monday, presenter='甲', category='模型计数与枚举'),
                Paper(date=monday, presenter='乙', category='SAT 与 SMT'),
                Paper(date=monday + timedelta(days=2), presenter='丙'),
                Paper(date=today, presenter='尚未归档', category='神经符号推理'),
            ])
            db.session.commit()

        page = self.client.get('/archive').text
        self.assertNotIn('week-details', page)
        self.assertNotIn('分色表示多篇', page)
        legend, weeks = page.split('class="chronicle"')
        for category in CATEGORIES:
            self.assertIn(f'class="block met" data-category="{category}"', legend)
        weeks = weeks.split('class="legend ribbon-guide"')[0]
        self.assertIn('甲（模型计数与枚举）、乙（SAT 与 SMT）、丙（其他）', weeks)
        self.assertNotIn('尚未归档', weeks)
        self.assertEqual(weeks.count('class="block met"'), 1)
        self.assertEqual(weeks.count('class="block gap"'), 4)
        self.assertEqual(weeks.count('class="paper-color"'), 3)
        for category in ('模型计数与枚举', 'SAT 与 SMT', '其他'):
            self.assertIn(f'class="paper-color" data-category="{category}"', weeks)

    def test_emnlp_first_authors_and_code_links(self):
        page = self.client.get('/about').text
        for title, first, repo in (
            ('SOLID', 'Weijie Yu', 'ejie22/SOLID'),
            ('RIGOR', 'Yuhang Dong', 'dongyuhang22/RIGOR'),
        ):
            with self.subTest(title=title):
                record = next(work for work in page.split('<article class="work"')[1:]
                              if title + ':' in work.split('</article>')[0])
                entry = record.split('</article>')[0]
                self.assertIn('EMNLP 2026', entry)
                self.assertIn('<p>' + first + ',', entry)
                self.assertIn(f'href="https://github.com/{repo}"', entry)
                self.assertIn('>论文 ↗</a>', entry)
                self.assertNotIn('<small>', entry.split('class="work-links">', 1)[1])

    def test_friends_and_teachers(self):
        page = self.client.get('/about').text
        self.assertNotIn('老师主页', page)
        friends = page.split('id="friends">')[1].split('</section>')[0]
        for url in ('https://people.ucas.ac.cn/~feifeima', 'https://lcs.ios.ac.cn/~zj/zj_chn.html'):
            self.assertIn(url, friends)
            self.assertEqual(page.count(url), 1)
        self.assertIn('马菲菲个人主页', friends)
        self.assertIn('张健个人主页', friends)
        self.assertEqual(friends.count('https://square16.org/'), 1)
        self.assertIn('https://star.ios.ac.cn/', friends)
        self.assertNotIn('ailuras.github.io', friends)
