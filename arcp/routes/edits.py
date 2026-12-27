"""排班和发表共用的并发检查及管理员恢复操作。"""
from flask import abort, flash, g, redirect, request
from sqlalchemy.orm.exc import StaleDataError

from arcp.extensions import db


def check_version(record):
    # 旧版表单没有版本号。带版本号的表单必须与打开时一致。
    if 'edit_version' in request.form and request.form.get('edit_version', type=int) != record.edit_version:
        raise StaleDataError()


def edit_conflict():
    db.session.rollback()
    flash('这条记录刚被别人改过。已载入最新内容，请核对后再保存。', 'warning')
    return redirect(request.path + ('?manage=1' if g.is_admin and request.args.get('manage') == '1' else ''))


def restore_revision(record):
    if not g.is_admin:
        abort(403)
    version = request.form.get('restore', type=int)
    for snapshot in record.edit_history or ():
        if snapshot['version'] == version:
            record.restore_fields(snapshot['values'])
            return
    abort(404)
