from uuid import uuid4

from arcp.extensions import db
from arcp.public_profiles import CAT_STYLES

# 年级取值范围：0~8；0 表示未入学，9 表示“其他”
GRADE_MIN = 0
GRADE_MAX = 8
GRADE_OTHER = 9
GRADE_CHOICES = list(range(GRADE_MIN, GRADE_MAX + 1)) + [GRADE_OTHER]


class Member(db.Model):
    """讨论班成员：将讲解人与邮箱绑定为同一身份。"""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    grade = db.Column(db.Integer, nullable=False, default=1)  # 0~8，9=其他
    email = db.Column(db.String(120))
    last_grade_update_year = db.Column(db.Integer, nullable=True)
    # 自定义排序值，安排新轮与后台展示均按此升序
    order_index = db.Column(db.Integer, nullable=False, default=0)
    # 归档标记：已毕业成员归档后不参与下拉、排轮与通知，但保留历史记录
    archived = db.Column(db.Boolean, nullable=False, default=False)

    # 未经管理员确认的旧成员默认不展示。归档只暂停展示，保留原有选择。
    is_public = db.Column(db.Boolean, nullable=False, default=False, server_default='0')
    avatar = db.Column(db.Integer)
    topic = db.Column(db.String(100), nullable=False, default='', server_default='')
    homepage = db.Column(db.String(2048), nullable=False, default='', server_default='')

    # 同一编号被重新分配时，旧表单也不能覆盖新成员。
    profile_version = db.Column(db.String(32), nullable=False, default=lambda: uuid4().hex,
                                onupdate=lambda: uuid4().hex)

    def save_profile(self, version, **fields):
        """只在表单版本仍然有效时更新，避免检查与提交之间的并发覆盖。"""
        if not version or version != self.profile_version:
            return False
        return Member.query.filter_by(id=self.id, profile_version=version).update(
            fields, synchronize_session=False
        ) == 1

    @property
    def avatar_style(self):
        return CAT_STYLES[(self.avatar or 0) % len(CAT_STYLES)]

    @property
    def avatar_hue(self):
        return ((self.avatar or 0) // len(CAT_STYLES) * 137) % 360

    @property
    def grade_label(self):
        if self.is_other_grade:
            return '其他'
        try:
            grade = int(self.grade)
        except (TypeError, ValueError):
            return '未知'
        if grade == 0:
            return '0年级'
        return f'{self.grade}年级'

    @property
    def is_other_grade(self):
        try:
            return int(self.grade) == GRADE_OTHER
        except (TypeError, ValueError):
            return False

    @property
    def is_schedulable(self):
        return not self.archived and not self.is_other_grade

    @property
    def grade_class(self):
        return 'grade-other' if self.is_other_grade else f'grade-{self.grade}'

    @property
    def grade_priority(self):
        # 数字越大年级越高、越靠前；取负值使升序排序时高年级在前
        try:
            if int(self.grade) == GRADE_OTHER:
                return 999
            return -int(self.grade)
        except (TypeError, ValueError):
            return 0


class MemberGrant(db.Model):
    """一个在册成员最多一条有效邀请。数据库不保存明文链接。"""
    member_id = db.Column(db.Integer, db.ForeignKey('member.id'), primary_key=True)
    digest = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)


class MemberSignIn(db.Model):
    """邮箱登录链接兑换后，仅保留该设备的登录凭据和到期时间。"""
    id = db.Column(db.Integer, primary_key=True)
    member_id = db.Column(db.Integer, db.ForeignKey('member.id'), nullable=False, index=True)
    digest = db.Column(db.String(64), unique=True, nullable=False)
    requested_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    confirmed = db.Column(db.Boolean, nullable=False, default=False)
