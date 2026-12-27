"""Revocable member access, separate from the administrator login."""
import hashlib
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import BoundedSemaphore

from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask_login import current_user
from flask_mail import Message
from sqlalchemy import text

from arcp.extensions import db, mail
from arcp.public_profiles import profile_fields
from arcp.models import Member, MemberGrant, MemberSignIn, Paper

access_bp = Blueprint('access', __name__)
LINK_DAYS = 30
mail_workers = ThreadPoolExecutor(max_workers=2)
mail_slots = BoundedSemaphore(24)


def active_member(digest):
    return (Member.query.join(MemberGrant)
            .filter(MemberGrant.digest == digest, MemberGrant.expires_at > datetime.utcnow(),
                    Member.archived.is_(False)).first())


@access_bp.before_app_request
def load_identity():
    if request.endpoint == 'static':
        return
    g.is_admin = current_user.is_authenticated and current_user.is_admin
    g.member = None
    if not g.is_admin and ('grant' in session or 'sign_in' in session):
        if 'sign_in' in session:
            g.member = (Member.query.join(MemberSignIn)
                        .filter(MemberSignIn.digest == session['sign_in'], MemberSignIn.confirmed,
                                MemberSignIn.expires_at > datetime.utcnow(), Member.archived.is_(False)).first())
        else:
            g.member = active_member(session['grant'])
        if not g.member:
            session.clear()
            flash('登录已失效，请重新登录。', 'warning')


@access_bp.after_app_request
def protect_pages(response):
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if request.endpoint != 'static':
        response.headers['Cache-Control'] = 'private, no-store'
    return response


def revoke_member(member_id):
    MemberGrant.query.filter_by(member_id=member_id).delete()
    MemberSignIn.query.filter_by(member_id=member_id).delete()


@access_bp.post('/admin/member/<int:member_id>/link')
def issue(member_id):
    if not g.is_admin:
        abort(403)
    member = Member.query.filter_by(id=member_id, archived=False).first_or_404()
    MemberSignIn.query.filter_by(member_id=member_id).delete()
    grant = db.session.get(MemberGrant, member.id)
    if not grant:
        grant = MemberGrant(member_id=member.id)
        db.session.add(grant)
    token = secrets.token_urlsafe(32)
    grant.digest = hashlib.sha256(token.encode()).hexdigest()
    grant.expires_at = datetime.utcnow() + timedelta(days=LINK_DAYS)
    db.session.commit()
    return render_template('access.html', token=token, member=member, days=LINK_DAYS)


@access_bp.post('/admin/member/<int:member_id>/revoke')
def revoke(member_id):
    if not g.is_admin:
        abort(403)
    revoke_member(member_id)
    db.session.commit()
    flash('链接已撤销，原会话也已失效。', 'success')
    return redirect(url_for('admin.internal'))


def _send_link(app, address):
    try:
        with app.app_context():
            _request_link(address)
    except Exception as exc:
        app.logger.error('组员登录邮件发送失败 (%s)', type(exc).__name__)
    finally:
        mail_slots.release()


def _request_link(address):
    # 仅向唯一匹配的在册邮箱发送。串行检查限额，邮件投递不占用数据库写锁。
    db.session.execute(text('BEGIN IMMEDIATE'))
    matches = Member.query.filter_by(archived=False).filter(
        db.func.lower(db.func.trim(Member.email)) == address).limit(2).all()
    if len(matches) != 1:
        return
    member = matches[0]
    now = datetime.utcnow()
    daily = MemberSignIn.query.filter(MemberSignIn.requested_at > now - timedelta(days=1))
    recent = daily.filter_by(member_id=member.id)
    if (recent.filter(MemberSignIn.requested_at > now - timedelta(minutes=2)).first()
            or recent.count() >= 6 or daily.count() >= 60):
        return
    MemberSignIn.query.filter(MemberSignIn.expires_at <= now,
                              MemberSignIn.requested_at < now - timedelta(days=1)).delete()
    token = secrets.token_urlsafe(32)
    recipient = member.email.strip()
    db.session.add(MemberSignIn(member_id=member.id, requested_at=now,
                                digest=hashlib.sha256(token.encode()).hexdigest(),
                                expires_at=now + timedelta(minutes=15)))
    db.session.commit()
    origin = current_app.config['MEMBER_LOGIN_ORIGIN']
    mail.send(Message(
        'ARCP 组员登录', recipients=[recipient],
        body='请在要登录的设备上打开以下链接并确认登录。链接仅可使用一次，15 分钟内有效。\n\n'
             f'{origin}/join#{token}\n\n请勿转发。如非本人申请，请忽略此邮件。',
    ))


@access_bp.post('/join/email')
def request_link():
    address = request.form.get('email', '').strip().lower()
    # 查询与投递都在后台完成，未知邮箱、已限流邮箱和有效邮箱的 HTTP 响应相同。
    if (current_app.config.get('MEMBER_LOGIN_ORIGIN') and 3 <= len(address) <= 120
            and address.count('@') == 1 and mail_slots.acquire(blocking=False)):
        mail_workers.submit(_send_link, current_app._get_current_object(), address)
    flash('如邮箱已登记，登录链接将发送到该邮箱。请在 15 分钟内使用，若未收到，请稍后重试或联系管理员。', 'info')
    return redirect(url_for('access.join'))


@access_bp.route('/join', methods=['GET', 'POST'])
def join():
    # 浏览器用 URL fragment 接收密钥，清空地址后经受 CSRF 保护的表单提交。
    if request.method == 'GET':
        return render_template('access.html')
    token = request.form.get('token', '')
    if len(token) != 43:
        return render_template('access.html', invalid=True), 403
    digest = hashlib.sha256(token.encode()).hexdigest()
    if active_member(digest):
        identity = {'grant': digest}
    else:
        # 一次性兑换，重复提交不能再创建会话。不同设备的登录互不覆盖。
        now = datetime.utcnow()
        device = secrets.token_hex(32)
        updated = MemberSignIn.query.filter(
            MemberSignIn.digest == digest, MemberSignIn.confirmed.is_(False),
            MemberSignIn.expires_at > now,
            MemberSignIn.member_id.in_(db.select(Member.id).filter_by(archived=False)),
        ).update(dict(confirmed=True, digest=device, expires_at=now + timedelta(days=LINK_DAYS)),
                 synchronize_session=False)
        if not updated:
            return render_template('access.html', invalid=True), 403
        db.session.commit()
        identity = {'sign_in': device}
    session.clear()
    session.update(identity)
    session.permanent = request.form.get('remember') == '1'
    return redirect(url_for('access.personal'))


@access_bp.get('/me')
def personal():
    if not g.member:
        return redirect(url_for('main.index'))
    papers = Paper.query.filter_by(owner_id=g.member.id).order_by(Paper.date.desc(), Paper.id).all()
    return render_template('personal.html', papers=papers)


@access_bp.post('/me/profile')
def update_profile():
    if not g.member or request.files or set(request.form) - {'csrf_token', 'profile_version', 'topic', 'homepage'}:
        abort(403)
    try:
        fields = profile_fields(request.form, g.member)
    except ValueError as exc:
        flash(str(exc), 'warning')
    else:
        if g.member.save_profile(request.form.get('profile_version'), **fields):
            db.session.commit()
            flash('个人资料已保存。', 'success')
        else:
            db.session.rollback()
            flash('资料已变动，本次修改未保存。请核对最新资料后重试。', 'warning')
    return redirect(url_for('access.personal', _anchor='profile'))


@access_bp.post('/leave')
def leave():
    if 'sign_in' in session:
        MemberSignIn.query.filter_by(digest=session['sign_in']).update(dict(expires_at=datetime.utcnow()))
        db.session.commit()
    session.clear()
    return redirect(url_for('main.index'))
