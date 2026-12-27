"""管理站点列表，改名或合并时同步当前记录和可恢复的旧版本。"""
from collections import Counter

from sqlalchemy.orm import load_only
from sqlalchemy.orm.exc import StaleDataError

from arcp.extensions import db
from arcp.models import Paper, Publication, SiteItem
from arcp.models.site import TONES
from arcp.publication_fields import https_url


LABELS = {'category': Paper.category, 'topic': Publication.topic}


def item_usage(kind):
    counts = Counter()
    if kind in LABELS:
        column = LABELS[kind]
        for name, history in db.session.query(column, column.class_.edit_history):
            # 一篇论文多次提到同一项只计一次，含已下架的发表。
            names = {entry['values'].get(kind) for entry in history or ()}
            names.add(name)
            counts.update(names)
    return counts


def _replace_label(kind, old, new):
    column = LABELS[kind]
    model = column.class_
    for record in model.query.options(load_only(column, model.edit_history, model.edit_version)):
        if getattr(record, kind) == old:
            setattr(record, kind, new)
        history = record.edit_history or []
        if any(entry['values'].get(kind) == old for entry in history):
            record.edit_history = [
                dict(entry, values={**entry['values'], kind: new})
                if entry['values'].get(kind) == old else entry for entry in history
            ]


def _save_item(kind, form, items, item):
    name = ' '.join(form.get('name', '').split())
    limit = 80 if kind == 'links' else 40
    if not name or len(name) > limit:
        raise ValueError(f'请填写 1 至 {limit} 个字符的名称。')
    if any(row is not item and row.name.casefold() == name.casefold() for row in items):
        raise ValueError('该名称已存在。')
    if item is None:
        position = items[-1].position + 1 if items else 0
        item = SiteItem(kind=kind, position=position)
        db.session.add(item)
    if kind == 'links':
        item.url = https_url(form.get('url', ''), '友情链接')
    if kind == 'category':
        if item.is_default and name != item.name:
            raise ValueError('默认分类「其他」不可改名。')
        item.tone = form.get('tone', item.tone or 'gray')
        if item.tone not in TONES:
            raise ValueError('请选择列表中的颜色。')
    if kind in LABELS and item.name and item.name != name:
        _replace_label(kind, item.name, name)
    item.name = name


def _delete_item(kind, form, items, item):
    if item.is_default:
        raise ValueError('默认分类「其他」不可删除。')
    if kind == 'topic' and len(items) <= 1:
        raise ValueError('请至少保留一个发表方向。')
    if kind in LABELS and item_usage(kind)[item.name]:
        target = next((row for row in items if row is not item and
                       row.name == form.get('replacement')), None)
        if not target:
            raise ValueError('该项仍有关联记录，请先选择要合并到的选项。')
        _replace_label(kind, item.name, target.name)
    db.session.delete(item)


def update_site_item(kind, form):
    items = SiteItem.ordered(kind).all()
    action = form.get('action')
    if action == 'add':
        _save_item(kind, form, items, None)
        return
    item = next((row for row in items if row.id == form.get('id', type=int)), None)
    if not item or form.get('edit_version', type=int) != item.edit_version:
        raise StaleDataError()
    if action == 'save':
        _save_item(kind, form, items, item)
    elif action == 'delete':
        _delete_item(kind, form, items, item)
    elif action in ('up', 'down'):
        index = items.index(item) + (-1 if action == 'up' else 1)
        if 0 <= index < len(items):
            other = items[index]
            other.position, item.position = item.position, other.position
    else:
        raise ValueError('请选择有效的操作。')
