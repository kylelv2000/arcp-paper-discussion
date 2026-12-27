"""组员可编辑已公开的发表，管理员负责新增、下架和恢复。"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from arcp.extensions import db
from arcp.models import Publication, SiteItem
from arcp.publication_fields import parse_publication
from arcp.routes.edits import check_version, edit_conflict, restore_revision

publications_bp = Blueprint('publications', __name__, url_prefix='/publications')


@publications_bp.before_request
def require_access():
    if not g.is_admin and not (g.member and request.endpoint == 'publications.edit'):
        abort(403)


@publications_bp.get('/manage')
def manage():
    query = Publication.query.options(db.joinedload(Publication.owner))
    papers = query.order_by(Publication.year.desc(), Publication.id.desc()).all()
    return render_template('publication_manage.html', papers=papers)


@publications_bp.route('/add', methods=['GET', 'POST'])
def add():
    return _form()


@publications_bp.route('/<int:id>/edit', methods=['GET', 'POST'])
def edit(id):
    query = Publication.query
    if not g.is_admin:
        query = query.filter_by(visible=True)
    return _form(query.filter_by(id=id).first_or_404())


def _form(paper=None):
    editing = paper is not None
    current_year = date.today().year
    in_admin = g.is_admin and request.args.get('manage') == '1'
    if request.method == 'POST':
        db.session.execute(text('BEGIN IMMEDIATE'))
    topics = SiteItem.names('topic')
    if request.method == 'POST':
        values = request.form
        if (request.files or set(values) - {'csrf_token', 'edit_version', 'restore', 'title',
                                            'authors', 'year', 'venue', 'topic', 'url', 'code'}):
            abort(403)
        try:
            if editing:
                check_version(paper)
                before = paper.public_fields()
            if 'restore' in values:
                if not editing:
                    abort(400)
                restore_revision(paper)
            else:
                data = parse_publication(values, current_year, topics)
                if not editing:
                    paper = Publication()
                    db.session.add(paper)
                paper.set_details(data)
            if editing:
                paper.remember_edit(before)
            db.session.commit()
        except StaleDataError:
            return edit_conflict()
        except ValueError as error:
            db.session.rollback()
            flash(str(error), 'warning')
        except IntegrityError:
            db.session.rollback()
            flash('这篇论文的标题或链接已收录。如需修改或恢复，请联系管理员。', 'warning')
        else:
            if paper.visible:
                flash('论文已更新。' if editing else '已添加到小组公开发表列表。', 'success')
                if in_admin:
                    return redirect(url_for('publications.manage', _anchor=f'entry-{paper.id}'))
                return redirect(url_for('main.about', _anchor=f'work-{paper.id}'))
            flash('修改已保存，论文仍处于下架状态。', 'success')
            return redirect(url_for('publications.manage', _anchor=f'entry-{paper.id}'))
    if editing and (request.method == 'GET' or 'restore' in request.form):
        values = {key: getattr(paper, key) for key in ('title', 'year', 'venue', 'topic', 'url', 'code')}
        values['authors'] = ', '.join(paper.authors)
    elif request.method == 'GET':
        values = {'year': current_year}
    return render_template('publication_form.html', paper=paper, values=values, topics=topics, in_admin=in_admin,
                           current_year=current_year, editing=editing,
                           hidden_entry=editing and not paper.visible)


@publications_bp.post('/<int:id>/hide')
def hide(id):
    return _set_visibility(id, False)


@publications_bp.post('/<int:id>/restore')
def restore(id):
    return _set_visibility(id, True)


def _set_visibility(id, visible):
    if not g.is_admin:
        abort(403)
    paper = db.get_or_404(Publication, id)
    paper.visible = visible
    db.session.commit()
    flash('论文已恢复公开。' if visible else '论文已下架，原记录已保留。', 'success')
    return redirect(url_for('publications.manage', _anchor=f'entry-{id}'))
