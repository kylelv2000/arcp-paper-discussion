"""公开论文的表单校验和去重，不访问外部网站或解析 DNS。"""
import re
import unicodedata
from urllib.parse import unquote, urlsplit, urlunsplit

from arcp.publications import PUBLICATIONS, RESEARCH_TOPICS, has_lead_author


_DOI = re.compile(r'10\.[0-9]{4,9}/[-._;()/+:A-Za-z0-9]+')
_RESOLVERS = {'doi.org', 'dx.doi.org'}
# ACL 的 DOI 可能含 v1/ 路径。已收录论文的详情页、PDF 和 DOI 共用一个键。
_ACL_DOIS = {
    paper['url'].rsplit('/', 1)[-1].lower(): urlsplit(paper['url']).path.lstrip('/').lower()
    for paper in PUBLICATIONS if paper['url'].startswith('https://doi.org/10.18653/')
}
_HOST = re.compile(
    r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+'
    r'(?:[a-z]{2,63}|xn--[a-z0-9-]{1,58}[a-z0-9])'
)
_LOCAL_SUFFIXES = (
    '.localhost', '.local', '.internal', '.lan', '.home', '.arpa',
    '.invalid', '.example', '.test', '.onion', '.localdomain',
)


def https_url(value, label):
    """只接受 HTTPS 域名链接。格式检查不保证域名实际指向的地址。"""
    error = f'{label}须为有效的公网 HTTPS 链接。'
    # urlsplit 会自动删除换行和制表符，必须在解析前检查原始输入。
    value = value.strip(' ')
    if len(value) > 2048:
        raise ValueError(f'{label}不能超过 2048 个字符。')
    decoded = unquote(value)
    if (re.search(r'\s|[<>"\x60]|%(?![0-9a-fA-F]{2})', value)
            or '\\' in decoded or any(unicodedata.category(c) in ('Cc', 'Cf') for c in decoded)):
        raise ValueError(error)
    try:
        parts = urlsplit(value)
    except ValueError:
        raise ValueError(error) from None
    host = parts.hostname or ''
    if (parts.scheme != 'https' or parts.netloc.lower() not in (host, host + ':443')
            or len(host) > 253 or not _HOST.fullmatch(host) or host.endswith(_LOCAL_SUFFIXES)):
        raise ValueError(error)
    return urlunsplit(('https', host, parts.path, parts.query, parts.fragment))


def _paper_url(value):
    if _DOI.fullmatch(value.strip(' ')):
        value = 'https://doi.org/' + value.strip(' ')
    normalized = https_url(value, '论文地址')
    parts = urlsplit(normalized)
    if parts.hostname in _RESOLVERS:
        doi = unquote(parts.path[1:]).rstrip('/')
        if not _DOI.fullmatch(doi) or any(segment in ('', '.', '..') for segment in doi.split('/')):
            raise ValueError('请填写完整的 DOI，例如 10.1145/3832221。')
        return 'https://doi.org/' + doi
    return normalized


def publication_key(url):
    """对已校验的链接或裸 DOI 生成稳定键，保留普通网址的路径大小写及查询参数。"""
    parts = urlsplit(url.strip())
    host = parts.hostname or ''
    path = parts.path.rstrip('/')
    doi = unquote(path).lstrip('/').lower()
    if (not host or host in _RESOLVERS) and _DOI.fullmatch(doi):
        return 'doi:' + doi
    if host == 'aclanthology.org':
        paper_id = doi[:-4] if doi.endswith('.pdf') else doi
        if paper_id in _ACL_DOIS:
            return 'doi:' + _ACL_DOIS[paper_id]
    return urlunsplit((parts.scheme, host, path, parts.query, ''))


def parse_publication(form, current_year, topics=RESEARCH_TOPICS):
    """验证发表信息，保留作者原始顺序，返回与请求对象无关的新字典。"""
    def field(key, label, limit):
        value = form.get(key, '')
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'请填写{label}。')
        if len(value.strip()) > limit:
            raise ValueError(f'{label}不能超过 {limit} 个字符。')
        return value.strip()

    title = field('title', '论文标题', 500)
    raw_authors = field('authors', '作者', 2000)
    authors = [name.strip() for name in re.split(r'[,，、;；\r\n]+', raw_authors) if name.strip()]
    if not authors or any(len(name) > 100 for name in authors):
        raise ValueError('请填写作者，每位作者姓名不超过 100 个字符。')
    if not has_lead_author(authors):
        raise ValueError('论文作者中须包含马菲菲老师（Feifei Ma 或马菲菲）。')
    year = str(form.get('year', '')).strip()
    if not re.fullmatch(r'[0-9]{4}', year) or not 1900 <= int(year) <= current_year:
        raise ValueError(f'发表年份须在 1900 至 {current_year} 年之间。')
    venue = field('venue', '会议或期刊', 100)
    topic = form.get('topic')
    if topic not in topics:
        raise ValueError('请选择有效的研究方向。')
    url = form.get('url', '')
    code = form.get('code', '')
    if not isinstance(url, str) or not url.strip():
        raise ValueError('请填写 DOI 或论文链接。')
    if not isinstance(code, str):
        raise ValueError('请填写有效的代码链接或留空。')
    return dict(
        title=title, authors=authors, year=int(year), venue=venue, topic=topic,
        url=_paper_url(url), code=https_url(code, '代码地址') if code.strip(' ') else '',
    )
