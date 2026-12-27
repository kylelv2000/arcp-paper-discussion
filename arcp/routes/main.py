import os
import uuid
from itertools import groupby
from datetime import datetime, timedelta
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import load_only
from sqlalchemy.orm.exc import StaleDataError
from flask import (
    Blueprint, g, has_request_context, render_template, redirect, url_for, request, flash,
    current_app, send_from_directory, abort,
)
from arcp.chronicle import build_chronicle
from arcp.oracle import HISTORY_WEEKS, draw
from arcp.routes.edits import check_version, edit_conflict, restore_revision
from arcp.extensions import db
from arcp.models import Member, Paper, Publication, SiteItem, ReimbursementAssignment, ReimbursementItem, WEEKDAY_LABELS
from arcp.services import (
    ordered_members, schedulable_members, next_open_meeting_date, discard_paper_pdf, check_schedule_weeks,
)

main_bp = Blueprint('main', __name__)
PDF_MIMETYPES = {'application/pdf', 'application/x-pdf'}
QUARTER_RANGES = {
    1: '1月 - 3月',
    2: '4月 - 6月',
    3: '7月 - 9月',
    4: '10月 - 12月',
}


def _current_year_quarter():
    today = datetime.now().date()
    return today.year, (today.month - 1) // 3 + 1


def _validate_pdf_upload(file):
    if not file:
        return None

    original_name = file.filename or ''
    if not original_name:
        return None

    if not original_name.lower().endswith('.pdf'):
        raise ValueError('只能上传 PDF 文件')

    stream = file.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise ValueError('PDF 文件不能为空')
    if size > current_app.config['MAX_PDF_UPLOAD_SIZE']:
        raise ValueError('PDF 文件不能超过 20MB')

    header = stream.read(4)
    stream.seek(0)
    if header != b'%PDF':
        raise ValueError('文件内容不是有效的 PDF')
    if file.mimetype and file.mimetype not in PDF_MIMETYPES:
        raise ValueError('只能上传 PDF 文件')

    return original_name


def _save_paper_pdf(paper, file):
    original_name = _validate_pdf_upload(file)
    if not original_name:
        return

    stored_name = f'{paper.id}-{uuid.uuid4().hex}.pdf'
    upload_dir = current_app.config['PAPER_UPLOAD_FOLDER']
    os.makedirs(upload_dir, exist_ok=True)

    try:
        file.save(os.path.join(upload_dir, stored_name))
    except OSError:
        discard_paper_pdf(stored_name)
        raise
    paper.pdf_filename = stored_name
    paper.pdf_original_filename = os.path.basename(original_name)


def _validate_reimbursement_content(content):
    value = (content or '').strip()
    if not value:
        raise ValueError('报销内容及用途不能为空')
    if len(value) > 500 or len(value.split()) > 200:
        raise ValueError('报销内容及用途最多 500 字符、200 词')
    return value


def _validate_reimbursement_amount(amount):
    try:
        value = float((amount or '').strip())
    except (TypeError, ValueError):
        raise ValueError('请输入有效的报销金额')
    if not 0.01 <= value <= 10000:
        raise ValueError('报销金额须在 0.01 到 10000 元之间')
    return round(value, 2)


def _reimbursement_records():
    """先限定可见范围，成员的权限只由已验证的会话决定。"""
    if g.is_admin:
        return ReimbursementItem.query
    if not g.member:
        abort(403)
    if request.method == 'POST':
        if (request.form.get('member_name', g.member.name) != g.member.name
                or 'owner_id' in request.form or 'member_id' in request.form):
            abort(403)
    return ReimbursementItem.query.filter_by(owner_id=g.member.id)


def _set_reimbursement_details(item):
    if request.form.get('reimbursement_confirmed') != '1':
        raise ValueError('请确认材料与审批提示')
    item.amount = _validate_reimbursement_amount(request.form.get('amount'))
    item.content = _validate_reimbursement_content(request.form.get('content'))
    item.materials_complete = True
    item.teacher_acknowledged = True
    item.updated_at = datetime.utcnow()


def _current_reimbursement_item(item_id):
    item = _reimbursement_records().filter_by(id=item_id).first_or_404()
    if (item.year, item.quarter) != _current_year_quarter():
        abort(403)
    return item


def _build_reimbursement_export_text(year, quarter, items):
    lines = [f'{year} Q{quarter} 报销']
    for index, item in enumerate(items, start=1):
        lines.append(f'{index}. {item.member_name}：金额{item.amount:.2f}，{item.content}')
    return '\n'.join(lines)


@main_bp.app_context_processor
def paper_display():
    context = dict(weekdays=WEEKDAY_LABELS, today=datetime.now().date())
    if not has_request_context():
        return context
    if request.endpoint != 'main.about':
        context['has_friends'] = db.session.query(SiteItem.id).filter_by(kind='links').first() is not None
    if request.endpoint in ('main.index', 'main.archive', 'access.personal', 'main.add_paper',
                            'main.edit_paper', 'admin.admin_dashboard'):
        colors = {item.name: item.tone for item in SiteItem.ordered('category')}
        context.update(categories=tuple(colors), category_colors=colors)
    return context


def _public_members(*fields):
    return (Member.query.filter_by(is_public=True, archived=False)
            .options(load_only(Member.id, Member.grade, *fields))
            .order_by(Member.order_index, Member.id))


@main_bp.route('/')
def index():
    today = datetime.now().date()
    upcoming = Paper.query.filter(Paper.date >= today).order_by(Paper.date, Paper.id).all()
    next_date = upcoming[0].date if upcoming else None
    featured = [paper for paper in upcoming if paper.date == next_date]
    later = upcoming[len(featured):]
    owners = {p.owner_id for p in upcoming if p.owner_id is not None}
    grades = {m.id: m for m in _public_members().filter(Member.id.in_(owners))} if owners else {}
    return render_template(
        'index.html', today=today, featured=featured, next_date=next_date, later=later, grades=grades,
        speakers=sorted({p.presenter for p in later}),
    )


@main_bp.get('/oracle')
def meeting_oracle():
    # 只在抽签时查询，排班临时变动后也会取到最新日期。
    today = datetime.now().date()
    next_date = (db.session.query(db.func.min(Paper.date))
                 .filter(Paper.date >= today).scalar())
    if not next_date:
        return {'date': None}
    names = (db.session.query(Paper.presenter).filter_by(date=next_date)
             .order_by(Paper.id).all())
    monday = today - timedelta(days=today.weekday())
    # 12 周最多 84 个不同的日期，再多取一天可区分长期空档和档案刚建立。
    dates = (db.session.query(Paper.date).filter(Paper.date < monday)
             .distinct().order_by(Paper.date.desc()).limit(HISTORY_WEEKS * 7 + 1))
    return dict(draw(next_date, monday, (d for d, in dates)),
                presenters=[name for name, in names], weekday=WEEKDAY_LABELS[next_date.weekday()])


@main_bp.get('/archive')
def archive():
    today = datetime.now().date()
    history = (Paper.query.filter(Paper.date < today)
               .order_by(Paper.date.desc(), Paper.id).all())
    years = [(year, list(group)) for year, group in groupby(history, lambda p: p.date.year)]
    # 只把公开在册成员的编号用于筛选。未绑定或不公开的旧排期仅展示当时的署名。
    public = {m.id: m.name for m in _public_members(Member.name)}
    keys = {}
    speakers = {}
    for paper in history:
        if paper.owner_id in public:
            key = f'member-{paper.owner_id}'
            speakers[key] = public[paper.owner_id]
        else:
            key = f'name-{paper.presenter}'
            speakers[key] = paper.presenter + ('（历史）' if paper.presenter in public.values() else '')
        keys[paper.id] = key
    weeks = build_chronicle(history, today)
    ribbons = [(year, list(group)) for year, group in groupby(weeks, lambda w: w['start'].year)]
    return render_template(
        'archive.html', today=today, years=years, count=len(history), ribbons=ribbons,
        first_day=history[-1].date if history else None, yesterday=today - timedelta(days=1),
        active_weeks=sum(w['state'] == 'met' for w in weeks),
        empty_weeks=sum(w['state'] in ('gap', 'empty') for w in weeks),
        speakers=dict(sorted(speakers.items(), key=lambda item: item[1])), speaker_keys=keys,
        selected_speaker='member-' + request.args.get('member_id', ''),
    )


@main_bp.get('/about')
def about():
    members = _public_members(Member.name, Member.avatar, Member.topic, Member.homepage).all()
    today = datetime.now().date()
    past = {owner for owner, in db.session.query(Paper.owner_id)
            .filter(Paper.date < today, Paper.owner_id.isnot(None)).distinct()}
    upcoming = {}
    for owner, paper_id in (db.session.query(Paper.owner_id, Paper.id)
                            .filter(Paper.date >= today, Paper.owner_id.isnot(None))
                            .order_by(Paper.date, Paper.id)):
        upcoming.setdefault(owner, paper_id)
    return render_template('about.html', speakers=members, past=past, upcoming=upcoming,
                           topics=SiteItem.names('topic'), friends=SiteItem.ordered('links').all(),
                           publications=Publication.published().all())


@main_bp.route('/reimbursements')
def reimbursements():
    if not g.is_admin and not g.member:
        return render_template('reimbursements.html')

    current_year, current_quarter = _current_year_quarter()
    year = request.args.get('year', current_year, type=int)
    quarter = request.args.get('quarter', current_quarter, type=int)
    if not 1 <= year <= 9999 or quarter not in QUARTER_RANGES:
        abort(400)
    is_current = (year, quarter) == (current_year, current_quarter)
    assignment = None
    if g.is_admin or is_current:
        assignment = ReimbursementAssignment.query.filter_by(year=year, quarter=quarter).first()
    items = (_reimbursement_records().filter_by(year=year, quarter=quarter)
             .order_by(ReimbursementItem.created_at, ReimbursementItem.id).all())
    return render_template(
        'reimbursements.html',
        year=year, quarter=quarter, is_current=is_current,
        ranges=QUARTER_RANGES, assignment=assignment, items=items,
        members=ordered_members() if g.is_admin and is_current else (),
        export_text=_build_reimbursement_export_text(year, quarter, items) if g.is_admin else None,
    )


@main_bp.route('/reimbursements/items/add', methods=['POST'])
def add_reimbursement_item():
    records = _reimbursement_records()
    year, quarter = _current_year_quarter()
    if (request.form.get('year', str(year)) != str(year)
            or request.form.get('quarter', str(quarter)) != str(quarter)):
        abort(403)
    member = g.member
    if g.is_admin:
        name = request.form.get('member_name', '').strip()
        member = Member.query.filter_by(name=name, archived=False).first()
        if not member:
            flash('请选择在册成员', 'warning')
            return redirect(url_for('main.reimbursements'))

    try:
        if records.filter_by(year=year, quarter=quarter, owner_id=member.id).first():
            raise ValueError('当前季度已有报销记录，请直接修改')
        item = ReimbursementItem(
            year=year, quarter=quarter, owner_id=member.id, member_name=member.name,
        )
        _set_reimbursement_details(item)
        db.session.add(item)
        db.session.commit()
        flash('报销事项已添加', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('当前季度已有报销记录，如有疑问请联系管理员', 'warning')
    except ValueError as error:
        db.session.rollback()
        flash(str(error), 'warning')
    return redirect(url_for('main.reimbursements'))


@main_bp.route('/reimbursements/items/<int:id>/edit', methods=['POST'])
def edit_reimbursement_item(id):
    item = _current_reimbursement_item(id)
    try:
        _set_reimbursement_details(item)
        db.session.commit()
        flash('报销事项已更新', 'success')
    except ValueError as error:
        db.session.rollback()
        flash(str(error), 'warning')
    return redirect(url_for('main.reimbursements'))


@main_bp.route('/reimbursements/items/<int:id>/delete', methods=['POST'])
def delete_reimbursement_item(id):
    item = _current_reimbursement_item(id)
    db.session.delete(item)
    db.session.commit()
    flash('报销事项已删除', 'success')
    return redirect(url_for('main.reimbursements'))


def _paper_location(paper):
    if g.is_admin and request.args.get('manage') == '1':
        return url_for('admin.admin_dashboard', _anchor=f'paper-{paper.id}' if paper else None)
    if not paper:
        return url_for('main.index')
    if request.args.get('personal') == '1' and g.member and g.member.id == paper.owner_id:
        endpoint = 'access.personal'
    else:
        endpoint = 'main.archive' if paper.date < datetime.now().date() else 'main.index'
    return url_for(endpoint, _anchor=f'paper-{paper.id}')


def _set_presenter(record, creating):
    if 'presenter_id' in request.form:
        selected = request.form['presenter_id']
        if not creating and (selected == 'keep' or selected == str(record.owner_id)):
            return  # 只改论文内容时，保留原署名和归属（包括已离组或未绑定的记录）。
        member_id = request.form.get('presenter_id', type=int)
        owner = Member.query.filter_by(id=member_id, archived=False).first()
    else:
        # 兼容升级前已打开的管理员表单。
        presenter = request.form.get('presenter', '').strip()
        if not creating and presenter == record.presenter:
            return
        owner = Member.query.filter_by(name=presenter, archived=False).first()
    if not owner or not owner.is_schedulable:
        raise ValueError('请选择可参与排期的成员')
    record.presenter, record.owner_id = owner.name, owner.id


def _read_paper_fields(record, creating):
    if not g.is_admin and set(request.form) - {'csrf_token', 'edit_version', 'date', 'category', 'title'}:
        abort(403)
    category = request.form.get('category', record.category or '其他')
    if category not in SiteItem.names('category'):
        raise ValueError('请选择有效的论文分类')
    if g.is_admin:
        _set_presenter(record, creating)
    record.category = category
    if creating or 'date' in request.form:
        try:
            day = datetime.strptime(request.form.get('date', ''), '%Y-%m-%d').date()
        except ValueError:
            raise ValueError('请填写有效的组会日期。') from None
        if day.year < 1900 or day.year == 9999:
            raise ValueError('请检查组会日期的年份。')
        record.date = day
    if 'title' in request.form:
        record.title = request.form['title'].strip()
        if len(record.title) > 200:
            raise ValueError('论文题目不能超过 200 个字符')


def _paper_form(paper=None):
    creating = paper is None
    can_upload = g.is_admin or bool(g.member and paper and g.member.id == paper.owner_id)
    if request.method == 'POST':
        if request.files and not can_upload:
            abort(403)
        record = Paper() if creating else paper
        old_pdf = new_pdf = record.pdf_filename
        old_date = record.date
        try:
            db.session.execute(text('BEGIN IMMEDIATE'))
            if not creating:
                check_version(record)
                before = record.public_fields()
            if 'restore' in request.form:
                if creating:
                    abort(400)
                restore_revision(record)
            else:
                _read_paper_fields(record, creating)
                if creating:
                    db.session.add(record)
                    db.session.flush()
                upload = request.files.get('pdf_file')
                if upload and upload.filename:
                    _save_paper_pdf(record, upload)
                elif g.is_admin and request.form.get('remove_pdf') == '1':
                    record.pdf_filename = record.pdf_original_filename = None
            new_pdf = record.pdf_filename
            if not creating:
                record.remember_edit(before)
            if creating or record.date != old_date:
                check_schedule_weeks([record.date])
            db.session.commit()
        except (ValueError, OSError, SQLAlchemyError) as exc:
            db.session.rollback()
            if new_pdf and new_pdf != old_pdf:
                discard_paper_pdf(new_pdf)
            if isinstance(exc, StaleDataError):
                return edit_conflict()
            flash(str(exc) if isinstance(exc, ValueError) else '保存失败，请稍后重试。', 'danger')
        else:
            if old_pdf and old_pdf != new_pdf:
                discard_paper_pdf(old_pdf)
            flash('论文安排已保存', 'success')
            return redirect(_paper_location(record))

    return render_template('paper_form.html', paper=paper, can_upload=can_upload,
                           back_url=_paper_location(paper),
                           members=schedulable_members() if g.is_admin else (),
                           default_date=next_open_meeting_date() if creating else paper.date)


@main_bp.route('/paper/add', methods=['GET', 'POST'])
def add_paper():
    if not g.is_admin:
        abort(403)
    return _paper_form()


@main_bp.route('/paper/edit/<int:id>', methods=['GET', 'POST'])
def edit_paper(id):
    if not g.is_admin and not g.member:
        abort(403)
    return _paper_form(db.get_or_404(Paper, id))


@main_bp.route('/paper/<int:id>/pdf')
def download_paper_pdf(id):
    paper = Paper.query.get_or_404(id)
    if not paper.pdf_filename:
        abort(404)

    path = os.path.join(current_app.config['PAPER_UPLOAD_FOLDER'], paper.pdf_filename)
    if not os.path.exists(path):
        abort(404)

    return send_from_directory(
        current_app.config['PAPER_UPLOAD_FOLDER'],
        paper.pdf_filename,
        as_attachment=True,
        download_name=paper.pdf_original_filename or 'paper.pdf',
        mimetype='application/pdf',
    )
