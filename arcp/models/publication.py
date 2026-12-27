"""已发表的成果。讲解排期独立存放在 Paper。"""
import unicodedata
from zlib import adler32

from arcp.extensions import db
from arcp.models.edit_history import Editable
from arcp.publication_fields import publication_key
from arcp.publications import PUBLICATIONS


class Publication(Editable, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('member.id', ondelete='SET NULL'), index=True)
    owner = db.relationship('Member')
    visible = db.Column(db.Boolean, nullable=False, default=True)
    title = db.Column(db.String(500), nullable=False)
    authors = db.Column(db.JSON, nullable=False)
    year = db.Column(db.Integer, nullable=False)
    venue = db.Column(db.String(100), nullable=False)
    topic = db.Column(db.String(40), nullable=False)
    url = db.Column(db.String(2048), nullable=False)
    code = db.Column(db.String(2048), nullable=False, default='')
    source = db.Column(db.String(2048))
    # 下架保留唯一键，避免同一篇被重复提交而重新公开。
    url_key = db.Column(db.Text, nullable=False, unique=True)
    title_key = db.Column(db.Text, nullable=False, unique=True)

    _public_keys = ('title', 'authors', 'year', 'venue', 'topic', 'url', 'code')

    @property
    def venue_hue(self):
        # 不使用随机化的 Python hash，年份及列表顺序不影响色相。
        name = unicodedata.normalize('NFKC', self.venue).casefold()
        return adler32(' '.join(name.split()).encode()) % 360

    def public_fields(self):
        return {key: getattr(self, key) for key in self._public_keys}

    def restore_fields(self, fields):
        self.set_details(fields)

    def set_details(self, fields):
        for key in self._public_keys:
            setattr(self, key, fields[key])
        self.url_key = publication_key(self.url)
        normalized = unicodedata.normalize('NFKC', self.title).casefold()
        self.title_key = ' '.join(normalized.split()).rstrip('.。')

    @classmethod
    def published(cls):
        return cls.query.filter_by(visible=True).order_by(cls.year.desc(), cls.id.desc())


def seed_publications():
    """只在表为空时导入选录。管理员的修改和下架状态不会因重启而丢失。"""
    if db.session.query(Publication.id).first() is not None:
        return
    for entry in reversed(PUBLICATIONS):
        paper = Publication(source=entry['source'])
        paper.set_details(entry)
        db.session.add(paper)
