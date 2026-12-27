from datetime import datetime, timedelta
from flask import Blueprint, abort, render_template, redirect, url_for, request, session, flash, jsonify, current_app
from flask_login import login_user, login_required, logout_user, current_user
from flask_mail import Message
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from arcp.models.site import SiteItem, TONES
from arcp.site_items import item_usage, update_site_item
from arcp.public_profiles import pick_avatar, profile_fields
from arcp.routes.access import revoke_member
from arcp.extensions import db, mail
from arcp.models import (
    User, Paper, Publication, EmailConfig, Member, MemberGrant, MemberSignIn, MeetingConfig, ReimbursementAssignment, ReimbursementItem,
    WEEKDAY_LABELS, GRADE_CHOICES, GRADE_MIN, GRADE_MAX, GRADE_OTHER,
)
from arcp.services import (
    ordered_members, archived_members, reset_member_order, next_order_index,
    notification_emails, schedule_new_round, build_notification_content, discard_paper_pdf,
    check_schedule_weeks,
)

admin_bp = Blueprint('admin', __name__)


def _parse_grade(raw, fallback):
    """将表单年级解析为 0~9 的整数，非法时返回 fallback。"""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return fallback
    return value if value == GRADE_OTHER or GRADE_MIN <= value <= GRADE_MAX else fallback

@admin_bp.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if current_user.is_authenticated:
        return redirect(url_for('admin.admin_dashboard'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password) and user.is_admin:
            if username == 'admin' and password == 'admin':
                flash('初始密码已停用，请从服务器终端设置新密码。', 'warning')
                return render_template('admin_login.html')
            session.clear()
            login_user(user)
            return redirect(url_for('admin.admin_dashboard'))
        else:
            flash('登录失败，请检查用户名和密码', 'danger')
    
    return render_template('admin_login.html')

@admin_bp.route('/admin/logout', methods=['POST'])
@login_required
def admin_logout():
    logout_user()
    flash('已退出登录', 'success')
    return redirect(url_for('main.index'))

@admin_bp.route('/admin/change_password', methods=['POST'])
@login_required
def change_admin_password_web():
    if not current_user.is_admin:
        flash('无权限修改密码', 'danger')
        return redirect(url_for('main.index'))
        
    current_password = request.form.get('current_password')
    new_password = request.form.get('new_password')
    confirm_password = request.form.get('confirm_password')
    
    # 验证当前密码
    if not current_user.check_password(current_password):
        flash('当前密码不正确', 'danger')
        return redirect(url_for('admin.internal', panel='password'))
    
    # 验证新密码长度
    if len(new_password) < 8:
        flash('新密码长度必须至少为8个字符', 'danger')
        return redirect(url_for('admin.internal', panel='password'))
    
    # 验证两次输入的新密码是否一致
    if new_password != confirm_password:
        flash('两次输入的新密码不一致', 'danger')
        return redirect(url_for('admin.internal', panel='password'))
    
    # 修改密码
    current_user.set_password(new_password)
    db.session.commit()
    flash('密码已成功修改', 'success')
    return redirect(url_for('admin.internal', panel='password'))

@admin_bp.route('/admin')
@login_required
def admin_dashboard():
    if not current_user.is_admin:
        flash('无权限访问此页面', 'danger')
        return redirect(url_for('main.index'))
    if 'reimbursement_year' in request.args:
        return redirect(url_for('admin.internal', panel='reimbursements',
                                reimbursement_year=request.args['reimbursement_year']))
    today = datetime.now().date()
    upcoming = Paper.query.filter(Paper.date >= today).order_by(Paper.date, Paper.id).all()
    past = Paper.query.filter(Paper.date < today).order_by(Paper.date.desc(), Paper.id).all()
    return render_template('admin_dashboard.html', upcoming=upcoming, past=past)


PANELS = {
    'members': '成员管理', 'category': '论文分类', 'topic': '发表方向', 'links': '友情链接',
    'meeting': '组会与通知', 'reimbursements': '报销负责人', 'password': '修改密码',
}


@admin_bp.get('/admin/internal')
@login_required
def internal():
    if not current_user.is_admin:
        abort(403)
    panel = request.args.get('panel', 'members')
    if panel not in PANELS:
        abort(404)
    context = dict(panel=panel, panels=PANELS)
    if panel == 'members':
        now = datetime.utcnow()
        context.update(
            members=ordered_members(), archived_members=archived_members(), grade_choices=GRADE_CHOICES,
            email_logins={row.member_id for row in db.session.query(MemberSignIn.member_id).filter(
                MemberSignIn.expires_at > now).distinct()},
            grants={grant.member_id: grant for grant in MemberGrant.query.filter(
                MemberGrant.expires_at > now)},
        )
    elif panel in ('category', 'topic', 'links'):
        context.update(items=SiteItem.ordered(panel).all(), usage=item_usage(panel), tones=TONES)
    elif panel == 'meeting':
        email = EmailConfig.query.first()
        if not email:
            email = EmailConfig()
            db.session.add(email)
            db.session.commit()
        context.update(email_config=email, meeting_config=MeetingConfig.query.first(),
                       weekday_labels=WEEKDAY_LABELS)
    elif panel == 'reimbursements':
        year = request.args.get('reimbursement_year', datetime.now().year, type=int)
        if not 1 <= year <= 9999:
            abort(400)
        context.update(reimbursement_year=year, members=ordered_members(), assignments={
            item.quarter: item.student for item in ReimbursementAssignment.query.filter_by(year=year)
        })
    return render_template('admin_internal.html', **context)


@admin_bp.post('/admin/internal/<kind>')
@login_required
def edit_site_item(kind):
    if not current_user.is_admin:
        abort(403)
    if kind not in ('links', 'category', 'topic'):
        abort(404)
    try:
        # 改名和合并期间，排期、发表表单不能再写入旧值。
        db.session.execute(text('BEGIN IMMEDIATE'))
        update_site_item(kind, request.form)
        db.session.commit()
        flash(f'{PANELS[kind]}已更新。', 'success')
    except (IntegrityError, StaleDataError):
        db.session.rollback()
        flash('列表已变动，请核对后重新操作。', 'warning')
    except ValueError as error:
        db.session.rollback()
        flash(str(error), 'warning')
    return redirect(url_for('admin.internal', panel=kind))


@admin_bp.route('/admin/meeting_config', methods=['POST'])
@login_required
def update_meeting_config():
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    meeting_config = MeetingConfig.query.first()
    if not meeting_config:
        meeting_config = MeetingConfig()
        db.session.add(meeting_config)

    try:
        weekday = int(request.form['weekday'])
    except (KeyError, ValueError):
        weekday = meeting_config.weekday
    if 0 <= weekday <= 6:
        meeting_config.weekday = weekday
    db.session.commit()
    flash('每周开会日已更新', 'success')
    return redirect(url_for('admin.internal', panel='meeting'))


@admin_bp.route('/admin/reimbursements', methods=['POST'])
@login_required
def update_reimbursements():
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    try:
        year = int(request.form.get('year'))
    except (TypeError, ValueError):
        flash('年份不正确', 'warning')
        return redirect(url_for('main.reimbursements'))

    for quarter in range(1, 5):
        student = request.form.get(f'q{quarter}', '').strip() or None
        assignment = ReimbursementAssignment.query.filter_by(
            year=year, quarter=quarter
        ).first()
        if not assignment:
            assignment = ReimbursementAssignment(year=year, quarter=quarter)
            db.session.add(assignment)
        assignment.student = student

    db.session.commit()
    flash(f'{year} 年报销负责人已更新', 'success')
    return redirect(url_for('admin.internal', panel='reimbursements', reimbursement_year=year))

@admin_bp.route('/admin/email_config', methods=['POST'])
@login_required
def update_email_config():
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403
        
    email_config = EmailConfig.query.first()
    if not email_config:
        email_config = EmailConfig()
        db.session.add(email_config)
    
    email_config.days_before = int(request.form['days_before'])
    time_str = request.form['notification_time']
    email_config.notification_time = datetime.strptime(time_str, '%H:%M').time()
    email_config.enabled = 'enabled' in request.form
    
    db.session.commit()
    flash('邮件通知设置已更新，下次检查时生效', 'success')
    return redirect(url_for('admin.internal', panel='meeting'))

def _profile_fields(member=None):
    form = request.form
    # 兼容升级前已经打开的编辑表单，避免仅修改年级时重置公开设置。
    if 'profile_form' in form or 'is_public' in form:
        visible = form.get('is_public') == '1'
    else:
        visible = member.is_public if member else True
    return dict(is_public=visible, **profile_fields(form, member))


@admin_bp.route('/admin/member/add', methods=['POST'])
@login_required
def add_member():
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    name = request.form.get('name', '').strip()
    grade = _parse_grade(request.form.get('grade'), GRADE_MIN)
    email = request.form.get('email', '').strip() or None

    if not name:
        flash('成员姓名不能为空', 'warning')
        return redirect(url_for('admin.internal'))
    if Member.query.filter_by(name=name).first():
        flash('该成员已存在', 'warning')
        return redirect(url_for('admin.internal'))

    try:
        profile = _profile_fields()
    except ValueError as exc:
        flash(str(exc), 'warning')
        return redirect(url_for('admin.internal'))

    used = {slot for slot, in db.session.query(Member.avatar).filter(Member.avatar.isnot(None))}
    update_year = datetime.now().year if datetime.now().month == 8 and grade != GRADE_OTHER else None
    member = Member(
        name=name,
        grade=grade,
        email=email,
        order_index=next_order_index(),
        last_grade_update_year=update_year,
        avatar=pick_avatar(used),
        **profile,
    )
    db.session.add(member)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash('成员名单已变动，请核对后重新添加。', 'warning')
        return redirect(url_for('admin.internal'))
    flash('成员已添加', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/edit/<int:id>', methods=['POST'])
@login_required
def edit_member(id):
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    member = Member.query.get_or_404(id)
    name = request.form.get('name', '').strip()
    grade = _parse_grade(request.form.get('grade'), member.grade)
    email = request.form.get('email', '').strip() or None

    if not name:
        flash('成员姓名不能为空', 'warning')
        return redirect(url_for('admin.internal'))
    existing = Member.query.filter_by(name=name).first()
    if existing and existing.id != member.id:
        flash('已存在同名成员', 'warning')
        return redirect(url_for('admin.internal'))

    try:
        profile = _profile_fields(member)
    except ValueError as exc:
        flash(str(exc), 'warning')
        return redirect(url_for('admin.internal'))

    identity_changed = member.name != name or member.email != email
    if not member.save_profile(request.form.get('profile_version'), name=name, grade=grade,
                               email=email, **profile):
        db.session.rollback()
        flash('成员资料已变动，本次修改未保存。请核对最新资料后重试。', 'warning')
        return redirect(url_for('admin.internal'))
    if identity_changed:
        revoke_member(id)
    db.session.commit()
    flash('成员信息已更新', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/delete/<int:id>', methods=['POST'])
@login_required
def delete_member(id):
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    member = Member.query.get_or_404(id)
    revoke_member(id)
    for record in (Paper, ReimbursementItem, Publication):
        record.query.filter_by(owner_id=id).update({'owner_id': None})
    db.session.delete(member)
    db.session.commit()
    flash('成员已删除', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/move/<int:id>/<direction>', methods=['POST'])
@login_required
def move_member(id, direction):
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    members = ordered_members()
    index = next((i for i, m in enumerate(members) if m.id == id), None)
    if index is None:
        flash('成员不存在', 'warning')
        return redirect(url_for('admin.internal'))

    swap = index - 1 if direction == 'up' else index + 1
    if 0 <= swap < len(members):
        a, b = members[index], members[swap]
        a.order_index, b.order_index = b.order_index, a.order_index
        db.session.commit()
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/reset_order', methods=['POST'])
@login_required
def reset_member_order_route():
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    reset_member_order()
    flash('已按年级（高年级优先）与姓名重置排序', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/archive/<int:id>', methods=['POST'])
@login_required
def archive_member(id):
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    member = Member.query.get_or_404(id)
    revoke_member(id)
    member.archived = True
    db.session.commit()
    flash(f'成员 {member.name} 已归档', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/member/unarchive/<int:id>', methods=['POST'])
@login_required
def unarchive_member(id):
    if not current_user.is_admin:
        return jsonify({'status': 'error', 'message': '无权限'}), 403

    member = Member.query.get_or_404(id)
    member.archived = False
    member.order_index = next_order_index()
    db.session.commit()
    flash(f'成员 {member.name} 已恢复为在册成员', 'success')
    return redirect(url_for('admin.internal'))

@admin_bp.route('/admin/send_notification_now', methods=['POST'])
@login_required
def send_notification_now():
    if not current_user.is_admin:
        flash('无权限访问此功能', 'danger')
        return redirect(url_for('main.index'))
    
    # 获取最近的讲解安排
    today = datetime.now().date()
    next_date = db.select(Paper.date).where(Paper.date >= today).order_by(Paper.date).limit(1)
    papers = Paper.query.filter(Paper.date == next_date.scalar_subquery()).order_by(Paper.id).all()

    if not papers:
        flash('没有找到未来的论文讲解安排', 'warning')
        return redirect(url_for('admin.admin_dashboard'))
    
    recipients = notification_emails()
    if not recipients:
        flash('没有收件人，请先在成员管理中为成员填写邮箱', 'warning')
        return redirect(url_for('admin.admin_dashboard'))

    subject, text_body, html_body = build_notification_content(papers)

    try:
        msg = Message(
            subject=subject,
            bcc=recipients,
            body=text_body,
            html=html_body,
            sender=('ARCP讨论班', current_app.config['MAIL_DEFAULT_SENDER'])
        )
        mail.send(msg)
        flash('通知邮件已成功发送', 'success')
    except Exception:
        flash('邮件发送失败，请检查邮件配置和收件地址。', 'danger')

    return redirect(url_for('admin.admin_dashboard'))

def _schedule_redirect():
    return redirect(url_for('admin.admin_dashboard' if request.args.get('manage') == '1' else 'main.index'))


@admin_bp.route('/paper/delete/<int:id>', methods=['POST'])
@login_required
def delete_paper(id):
    if not current_user.is_admin:
        flash('无权限删除论文安排', 'danger')
        return redirect(url_for('main.index'))

    paper = Paper.query.get_or_404(id)
    filename = paper.pdf_filename
    db.session.delete(paper)
    db.session.commit()
    discard_paper_pdf(filename)
    flash('论文安排已删除', 'success')
    return _schedule_redirect()

@admin_bp.route('/papers/new_round', methods=['POST'])
@login_required
def new_round():
    if not current_user.is_admin:
        flash('无权限执行此操作', 'danger')
        return redirect(url_for('main.index'))

    count, message = schedule_new_round()
    flash(message, 'success' if count else 'warning')
    return _schedule_redirect()

@admin_bp.route('/papers/shift/<direction>', methods=['POST'])
@login_required
def shift_papers(direction):
    if not current_user.is_admin:
        flash('无权限执行此操作', 'danger')
        return redirect(url_for('main.index'))

    today = datetime.now().date()
    # 获取所有未过期的论文安排
    future_papers = Paper.query.filter(Paper.date >= today).all()
    
    if not future_papers:
        flash('没有找到未来的论文安排', 'warning')
        return _schedule_redirect()
    
    # 根据方向决定是顺延还是提前
    days = 7 if direction == 'forward' else -7
    
    # 修改日期
    for paper in future_papers:
        paper.date = paper.date + timedelta(days=days)
    try:
        check_schedule_weeks(paper.date for paper in future_papers)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), 'warning')
        return _schedule_redirect()
    
    if direction == 'forward':
        flash(f'已将{len(future_papers)}个未过期安排顺延一周', 'success')
    else:
        flash(f'已将{len(future_papers)}个未过期安排提前一周', 'success')
    
    return _schedule_redirect()
