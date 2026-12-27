"""应用启动时的数据库自举与轻量迁移。

项目未使用 Alembic，新增的表通过 SQLAlchemy 自动补齐；
对于历史部署，将已有讲解人/收件人迁移为成员，保证下拉与通知可用。
"""
import os
from sqlalchemy import MetaData, Table, UniqueConstraint, inspect, select, text
from sqlalchemy.schema import CreateTable
from arcp.categories import CATEGORIES, historical_category
from arcp.publications import RESEARCH_TOPICS
from arcp.extensions import db
from arcp.models import Member, MeetingConfig, EmailRecipient, Paper, Publication, SiteItem
from arcp.models.publication import seed_publications
from arcp.public_profiles import LEGACY_PROFILES, pick_avatar
from arcp.services import auto_update_grades


def ensure_database(app):
    with app.app_context():
        os.makedirs(app.config['PAPER_UPLOAD_FOLDER'], exist_ok=True)

        # 在同一 SQLite 写事务里检查、建表和回填。并发启动的进程依次检查。
        db.session.execute(text('BEGIN IMMEDIATE'))
        connection = db.session.connection()
        existing_tables = set(inspect(connection).get_table_names())
        db.metadata.create_all(bind=connection)
        migrate_profiles = _ensure_columns()

        # 确保存在每周开会日配置
        if not MeetingConfig.query.first():
            db.session.add(MeetingConfig())

        # 首次引入成员表时，从历史数据迁移成员，避免下拉为空、收件人丢失
        if 'member' not in existing_tables:
            _seed_members_from_history()

        db.session.flush()
        _bind_existing_owners()
        _initialize_profiles(migrate_profiles)
        seed_publications()
        if 'site_item' not in existing_tables:
            _seed_site_items()
        db.session.commit()
        auto_update_grades()


def _seed_site_items():
    """只在建表时导入默认项及旧库自定义值。清空友情链接后重启也不会补回。"""
    links = (
        ('SQuARE 研究组', 'https://square16.org/zh/'),
        ('STAR 软件测试与分析研究室', 'https://star.ios.ac.cn/'),
        ('马菲菲个人主页', 'https://people.ucas.ac.cn/~feifeima'),
        ('张健个人主页', 'https://lcs.ios.ac.cn/~zj/zj_chn.html'),
    )
    for index, (name, url) in enumerate(links):
        db.session.add(SiteItem(kind='links', position=index, name=name, url=url))
    colors = dict(zip(CATEGORIES, ('blue', 'green', 'orange', 'purple', 'teal', 'pink', 'gray')))
    for kind, column, defaults in (('category', Paper.category, CATEGORIES),
                                   ('topic', Publication.topic, RESEARCH_TOPICS)):
        names = list(defaults)
        for name, in db.session.query(column).distinct().order_by(column):
            if name and name not in names:
                names.append(name)
        for index, name in enumerate(names):
            tone = colors.get(name, 'gray') if kind == 'category' else None
            db.session.add(SiteItem(kind=kind, position=index, name=name, tone=tone))


def _initialize_profiles(migrate_profiles):
    """旧库只公开姓名和已有排班归属都能核对的在册成员，不从邮箱推断身份。"""
    if migrate_profiles:
        profiles = {profile['name']: profile for profile in LEGACY_PROFILES}
        confirmed = (Member.query.join(Paper, Paper.owner_id == Member.id)
                     .filter(Member.archived.is_(False), Member.name.in_(profiles),
                             Paper.presenter == Member.name).all())
        for member in confirmed:
            member.is_public = True
            member.topic = profiles[member.name]['topic']
            member.homepage = profiles[member.name]['url']

    missing = (Member.query.filter_by(avatar=None)
               .order_by(Member.is_public.desc(), Member.id).all())
    if missing:
        used = {slot for slot, in db.session.query(Member.avatar).filter(Member.avatar.isnot(None))}
        for member in missing:
            member.avatar = pick_avatar(used)
            used.add(member.avatar)


def _bind_existing_owners():
    # 仅在首次增加列时按唯一姓名绑定历史记录。删除成员后即使重名也不会继承权限。
    inspector = inspect(db.session.connection())
    for table, name in (('paper', 'presenter'), ('reimbursement_item', 'member_name')):
        if 'owner_id' not in {col['name'] for col in inspector.get_columns(table)}:
            db.session.execute(text(
                f'ALTER TABLE {table} ADD COLUMN owner_id INTEGER REFERENCES member(id) ON DELETE SET NULL'
            ))
            db.session.execute(text(
                f'UPDATE {table} SET owner_id = (SELECT id FROM member WHERE member.name = {table}.{name})'
            ))
    _migrate_claim_identity()


def _migrate_claim_identity():
    """每季按成员编号限一笔。保留旧记录上的姓名，但不占用同名新成员的名额。"""
    connection = db.session.connection()
    name = 'uq_reimbursement_item_member_quarter'
    constraints = inspect(connection).get_unique_constraints('reimbursement_item')
    if any(c['name'] == name for c in constraints):
        # SQLite 不能直接移除表级 UNIQUE。复制实际列和约束，避免遗漏旧附件字段。
        metadata = MetaData()
        old = Table('reimbursement_item', metadata, autoload_with=connection)
        new = old.to_metadata(metadata, name='reimbursement_item_migrating')
        legacy = next(c for c in new.constraints if isinstance(c, UniqueConstraint) and c.name == name)
        new.constraints.remove(legacy)
        # 旧表由 ALTER TABLE 添加的行内外键，在反射时可能丢失 ON DELETE。
        for fk in new.foreign_key_constraints:
            if fk.column_keys == ['owner_id']:
                fk.ondelete = 'SET NULL'
        extras = connection.execute(text(
            "SELECT sql FROM sqlite_master WHERE tbl_name='reimbursement_item' "
            "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
        )).scalars().all()
        connection.execute(CreateTable(new))
        connection.execute(new.insert().from_select(old.c.keys(), select(old)))
        connection.execute(text('DROP TABLE reimbursement_item'))
        connection.execute(text('ALTER TABLE reimbursement_item_migrating RENAME TO reimbursement_item'))
        for statement in extras:
            connection.exec_driver_sql(statement)
    db.session.execute(text(
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_item_owner_quarter '
        'ON reimbursement_item(year, quarter, owner_id)'
    ))


def _ensure_columns():
    """针对 SQLite 的轻量列迁移：缺失则 ALTER TABLE 补齐。"""
    inspector = inspect(db.session.connection())
    tables = inspector.get_table_names()
    for table in ('paper', 'publication'):
        if table not in tables:
            continue
        columns = {column['name'] for column in inspector.get_columns(table)}
        if 'edit_version' not in columns:
            db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN edit_version INTEGER NOT NULL DEFAULT 1'))
        if 'edit_history' not in columns:
            db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN edit_history JSON'))

    if 'member' not in tables:
        return
    columns = {col['name'] for col in inspector.get_columns('member')}
    if 'profile_version' not in columns:
        db.session.execute(text("ALTER TABLE member ADD COLUMN profile_version VARCHAR(32) NOT NULL DEFAULT ''"))
        db.session.execute(text('UPDATE member SET profile_version=lower(hex(randomblob(16)))'))
    for column, declaration in (
        ('avatar', 'INTEGER'),
        ('topic', "VARCHAR(100) NOT NULL DEFAULT ''"),
        ('homepage', "VARCHAR(2048) NOT NULL DEFAULT ''"),
        ('is_public', 'BOOLEAN NOT NULL DEFAULT 0'),
    ):
        if column not in columns:
            db.session.execute(text(f'ALTER TABLE member ADD COLUMN {column} {declaration}'))
    db.session.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS uq_member_avatar ON member(avatar)'))
    if 'archived' not in columns:
        db.session.execute(text(
            'ALTER TABLE member ADD COLUMN archived BOOLEAN NOT NULL DEFAULT 0'
        ))
    if 'last_grade_update_year' not in columns:
        db.session.execute(text(
            'ALTER TABLE member ADD COLUMN last_grade_update_year INTEGER'
        ))

    # 历史的字符串年级（phd/master）迁移为 1~8 的整数年级
    db.session.execute(text("UPDATE member SET grade='5' WHERE grade='phd'"))
    db.session.execute(text("UPDATE member SET grade='2' WHERE grade='master'"))
    db.session.execute(text("UPDATE member SET grade='9' WHERE grade='other'"))
    # 其余非 0~9 的非法值统一回落为 1 年级
    db.session.execute(text("UPDATE member SET grade='1' WHERE grade NOT GLOB '[0-9]'"))

    if 'paper' in tables:
        paper_columns = {col['name'] for col in inspector.get_columns('paper')}
        if 'category' not in paper_columns:
            db.session.execute(text(
                "ALTER TABLE paper ADD COLUMN category VARCHAR(40) NOT NULL DEFAULT '其他'"
            ))
            # 只在首次新增分类列时匹配历史题名，不覆盖组员以后选择的分类。
            for paper_id, title in db.session.execute(text('SELECT id, title FROM paper')).all():
                category = historical_category(title)
                if category != '其他':
                    db.session.execute(text('UPDATE paper SET category=:category WHERE id=:id'),
                                       {'category': category, 'id': paper_id})
        if 'pdf_filename' not in paper_columns:
            db.session.execute(text('ALTER TABLE paper ADD COLUMN pdf_filename VARCHAR(255)'))
        if 'pdf_original_filename' not in paper_columns:
            db.session.execute(text('ALTER TABLE paper ADD COLUMN pdf_original_filename VARCHAR(255)'))

    if 'reimbursement_item' in tables:
        item_columns = {col['name'] for col in inspector.get_columns('reimbursement_item')}
        if 'amount' not in item_columns:
            db.session.execute(text(
                'ALTER TABLE reimbursement_item ADD COLUMN amount FLOAT NOT NULL DEFAULT 0'
            ))
        if 'materials_complete' not in item_columns:
            db.session.execute(text(
                'ALTER TABLE reimbursement_item ADD COLUMN materials_complete BOOLEAN NOT NULL DEFAULT 0'
            ))
        if 'teacher_acknowledged' not in item_columns:
            db.session.execute(text(
                'ALTER TABLE reimbursement_item ADD COLUMN teacher_acknowledged BOOLEAN NOT NULL DEFAULT 0'
            ))
    return 'is_public' not in columns


def _seed_members_from_history():
    seen = set()
    order = 0

    # 1) 已有讲解人 -> 成员（年级未知，默认 1 年级，邮箱留空待补全）
    for (name,) in db.session.query(Paper.presenter).distinct():
        if name and name not in seen:
            db.session.add(Member(name=name, grade=1, email=None, order_index=order))
            seen.add(name)
            order += 1

    # 2) 已有邮件收件人 -> 成员（仅有邮箱，用邮箱本地名占位姓名）
    for recipient in EmailRecipient.query.all():
        local = recipient.email.split('@')[0]
        name = local
        suffix = 1
        while name in seen:
            suffix += 1
            name = f'{local}{suffix}'
        db.session.add(Member(name=name, grade=1, email=recipient.email, order_index=order))
        seen.add(name)
        order += 1
