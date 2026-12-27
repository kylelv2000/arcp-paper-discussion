// Only remember the position and public filters. Never cache page HTML or form data.
function rememberPosition() {
    const state = { scroll: window.scrollY };
    const main = document.querySelector('main');
    if (main.querySelector('[data-list]')) {
        state.filters = {
            speaker: main.querySelector('#speaker')?.value,
            category: main.querySelector('#category')?.value,
            search: main.querySelector('#search')?.value,
            week: main.querySelector('.week[aria-pressed=true]')?.dataset.start,
            pending: !!main.querySelector('[data-filter=pending][aria-pressed=true]'),
        };
    } else if (main.querySelector('#publications')) {
        state.filters = {
            search: main.querySelector('#publications input[type=search]').value,
            year: main.querySelector('button[data-year][aria-pressed=true]').dataset.year,
            topic: main.querySelector('button[data-topic][aria-pressed=true]').dataset.topic,
        };
    }
    history.replaceState(state, '');
}

// Start the tab's CSS in parallel with its first GET. Subsequent visits reuse it.
function loadStyle(href) {
    if (!href) return;
    const url = new URL(href, location.origin);
    const existing = [...document.querySelectorAll('link[rel=stylesheet]')].find(link => link.href === url.href);
    if (existing?.sheet) return;
    return new Promise((resolve, reject) => {
        const link = existing || document.createElement('link');
        link.addEventListener('load', resolve, { once: true });
        link.addEventListener('error', reject, { once: true });
        if (!existing) {
            link.rel = 'stylesheet';
            link.href = url.href;
            document.head.append(link);
        }
    });
}

export function enableNavigation(mountPage) {
    let page = new AbortController();
    mountPage(page.signal);
    if (!document.querySelector('main[data-view]')) return;

    const tabs = [...document.querySelectorAll('.tabs a')];
    const paths = new Set(tabs.map(tab => tab.pathname));
    const pageKey = url => url.pathname + url.search;
    let displayed = pageKey(location);
    let pending;
    history.scrollRestoration = 'manual';

    function markLocation() {
        for (const tab of tabs) {
            if (tab.pathname === location.pathname) tab.setAttribute('aria-current', 'page');
            else tab.removeAttribute('aria-current');
        }
        // pushState does not update :target on a newly inserted paper.
        document.querySelector('main .linked-paper')?.classList.remove('linked-paper');
        const target = document.getElementById(location.hash.slice(1));
        if (target?.matches('.paper-row, .work')) target.classList.add('linked-paper');
        return target;
    }

    function position(state) {
        const target = markLocation();
        if (state?.scroll != null) window.scrollTo(0, state.scroll);
        else if (target) target.scrollIntoView();
        else window.scrollTo(0, 0);
    }

    function cancelRequest() {
        pending?.abort();
        pending = null;
        document.querySelector('main').removeAttribute('aria-busy');
    }

    function replaceContent(doc, main, state) {
        page.abort();
        page = new AbortController();
        document.title = doc.title;
        // Session expiry and CSRF rotation must reach the persistent account controls too.
        const account = document.querySelector('.account');
        const fresh = doc.querySelector('.account');
        if (!account.isEqualNode(fresh)) account.replaceChildren(...fresh.childNodes);
        const footer = document.querySelector('.site-footer');
        const newFooter = doc.querySelector('.site-footer');
        if (!footer.isEqualNode(newFooter)) footer.replaceWith(newFooter);
        document.querySelectorAll('body > .notice').forEach(notice => notice.remove());
        document.querySelector('main').replaceWith(...doc.querySelectorAll('body > .notice'), main);
        mountPage(page.signal, state?.filters);
        main.focus({ preventScroll: true });
    }

    async function visit(url, restore = false) {
        cancelRequest();
        const state = restore ? history.state : null;
        if (pageKey(url) === displayed) {
            if (!restore && url.href !== location.href) history.pushState(null, '', url);
            position(state);
            return;
        }

        const request = new AbortController();
        pending = request;
        document.querySelector('main').setAttribute('aria-busy', 'true');
        try {
            const tab = tabs.find(item => item.pathname === url.pathname)
                || document.querySelector('.account [data-admin]');
            const [response] = await Promise.all([
                fetch(url, { mode: 'same-origin', cache: 'no-store', signal: request.signal }),
                loadStyle(tab?.dataset.style),
            ]);
            if (!response.ok || response.redirected || !response.headers.get('Content-Type')?.startsWith('text/html')) {
                throw new Error('Expected a site page');
            }
            const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
            if (request.signal.aborted) return;
            const main = doc.querySelector('main[data-view]');
            if (!main) throw new Error('Page requires regular navigation');
            if (!restore) history.pushState(null, '', url);
            displayed = pageKey(url);
            replaceContent(doc, main, state);
            position(state);
        } catch (error) {
            if (!request.signal.aborted) {
                if (restore || location.href === url.href) location.reload();
                else location.assign(url);
            }
        } finally {
            if (pending === request) cancelRequest();
        }
    }

    // 浏览器的前进、后退不会触发站内链接点击。筛选一经改变就更新当前历史项。
    // 只监听公开列表，避免记录报销和编辑表单中的输入。
    function rememberFilters(event) {
        if (pending || pageKey(location) !== displayed) return;
        if (!event.target.closest('[data-list], #publications')) return;
        rememberPosition();
    }
    document.addEventListener('input', event => {
        if (event.target.matches('input[type=search]')) rememberFilters(event);
    });
    document.addEventListener('change', event => {
        if (event.target.matches('#speaker, #category')) rememberFilters(event);
    });
    document.addEventListener('click', event => {
        if (event.target.closest('button[data-topic], button[data-year], [data-filter], .week, .month-choice button')) {
            rememberFilters(event);
        }
    });
    document.addEventListener('keydown', event => {
        if (event.target.closest('.week') && event.defaultPrevented) rememberFilters(event);
    });

    document.addEventListener('click', event => {
        const link = event.target.closest('a[href]');
        if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
            event.shiftKey || event.altKey || link.target || link.hasAttribute('download')) return;
        const url = new URL(link.href);
        cancelRequest();
        if (url.origin !== location.origin || !(paths.has(url.pathname) || link.matches('[data-personal], [data-admin]'))) return;

        rememberPosition();
        // Let the browser handle in-page anchors, including :target and keyboard focus.
        if (url.hash && pageKey(url) === pageKey(location)) {
            displayed = pageKey(url);
            return;
        }
        event.preventDefault();
        visit(url);
    });
    document.addEventListener('submit', cancelRequest);
    window.addEventListener('pagehide', cancelRequest);
    window.addEventListener('popstate', () => visit(new URL(location.href), true));
    window.addEventListener('hashchange', markLocation);
    markLocation();
}
