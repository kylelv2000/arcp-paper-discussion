"""后台维护的链接、论文分类和发表方向。"""
from arcp.extensions import db


TONES = {
    'blue': '蓝色', 'green': '绿色', 'orange': '橙色', 'purple': '紫色',
    'teal': '青色', 'pink': '粉色', 'gray': '灰色', 'yellow': '黄色', 'coral': '珊瑚红',
}


class SiteItem(db.Model):
    __table_args__ = (
        db.UniqueConstraint('kind', 'name'),
        {'sqlite_autoincrement': True},
    )

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(16), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    position = db.Column(db.Integer, nullable=False)
    url = db.Column(db.String(2048))
    tone = db.Column(db.String(12))
    edit_version = db.Column(db.Integer, nullable=False)
    __mapper_args__ = {'version_id_col': edit_version}

    @property
    def is_default(self):
        return self.kind == 'category' and self.name == '其他'

    @classmethod
    def ordered(cls, kind):
        return cls.query.filter_by(kind=kind).order_by(cls.position, cls.id)

    @classmethod
    def names(cls, kind):
        return tuple(name for name, in cls.ordered(kind).with_entities(cls.name))
