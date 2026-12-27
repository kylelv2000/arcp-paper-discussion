import { mountChronicle } from './chronicle.js';
import { enableNavigation } from './navigation.js';
import { enhancePicker } from './speaker.js';

document.addEventListener('submit', event => {
    const question = event.target.dataset.confirm;
    if (question && !window.confirm(question)) event.preventDefault();
});

// Keep the credential out of request URLs, logs and copied navigation links.
const grantURL = document.getElementById('grant-url');
if (grantURL) grantURL.value = new URL(grantURL.value, location.origin).href;
const join = document.getElementById('join-form');
if (join) {
    const hint = document.getElementById('join-hint');
    const emailForm = document.getElementById('email-form');
    const instructions = hint.textContent;
    function readLink() {
        const token = location.hash.slice(1);
        history.replaceState(null, '', location.pathname);
        const valid = /^[A-Za-z0-9_-]{43}$/.test(token);
        join.elements.token.value = valid ? token : '';
        join.hidden = !valid;
        if (emailForm) emailForm.hidden = valid;
        hint.textContent = valid
            ? '请确认这是你本人申请或管理员私发给你的链接。公共设备请勿保持登录。'
            : instructions;
    }
    readLink();
    // 在组员登录说明页打开完整链接时，浏览器只切换片段，不会重新加载页面。
    window.addEventListener('hashchange', readLink);
}

document.addEventListener('click', async event => {
    event.target.closest('[data-dismiss]')?.closest('.notice')?.remove();
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    const original = button.textContent;
    const source = document.getElementById(button.dataset.copy);
    const text = source.value ?? source.textContent;
    try {
        await navigator.clipboard.writeText(text);
        button.textContent = '已复制 ✓';
    } catch {
        window.prompt('请手动复制以下内容', text);
    }
    setTimeout(() => { button.textContent = original; }, 1800);
});

function mountList(list, saved) {
    const speaker = list.querySelector('#speaker');
    const query = list.querySelector('#search');
    const category = list.querySelector('#category');
    const rows = [...list.querySelectorAll('.paper-row')];
    const labels = new Map([...speaker.options].map(o => [o.value, o.text]));
    const filters = list.querySelectorAll('[data-filter]');
    const count = document.getElementById('count');
    let pending = saved?.pending || false;
    if (saved) {
        if (query) query.value = saved.search;
        for (const select of [speaker, category]) {
            if (select && [...select.options].some(o => o.value === saved[select.id])) {
                select.value = saved[select.id];
            }
        }
        filters.forEach(item => item.setAttribute('aria-pressed', (item.dataset.filter === 'pending') === pending));
    }
    function filterRows() {
        const term = query?.value.trim().toLowerCase() || '';
        let visible = 0;
        for (const row of rows) {
            const key = row.dataset.speakerKey || row.dataset.speaker;
            const name = row.dataset.speaker + ' ' + labels.get(key);
            const title = row.querySelector('.paper-title').textContent;
            row.hidden = (speaker.value && speaker.value !== key)
                || (category?.value && category.value !== row.dataset.category)
                || (pending && row.dataset.pending !== '1')
                || !(name + ' ' + title).toLowerCase().includes(term);
            if (!row.hidden) visible++;
        }
        for (const section of list.querySelectorAll('.archive-year')) {
            section.hidden = !section.querySelector('.paper-row:not([hidden])');
        }
        list.querySelector('p.empty').hidden = visible > 0;
        if (count) count.textContent = visible;
    }
    filters.forEach(button => button.addEventListener('click', () => {
        filters.forEach(item => item.setAttribute('aria-pressed', item === button));
        pending = button.dataset.filter === 'pending';
        filterRows();
    }));
    speaker.addEventListener('change', filterRows);
    query?.addEventListener('input', filterRows);
    category?.addEventListener('change', filterRows);
    if (query) {
        const params = new URLSearchParams(location.search);
        const name = params.get('speaker');
        if (!saved && name && !params.has('member_id')) {
            const match = [...speaker.options].find(o => o.text === name);
            if (match) speaker.value = match.value;
        }
        list.querySelector('.history-strip')?.addEventListener('click', event => {
            const link = event.target.closest('a[href^="#paper-"]');
            if (!link) return;
            query.value = speaker.value = category.value = '';
            category.dispatchEvent(new Event('change'));
            speaker.dispatchEvent(new Event('change'));
            if (name || params.has('member_id')) history.replaceState(null, '', location.pathname);
        });
    }
    filterRows();
}

function mountOracle(oracle, signal) {
    const title = oracle.querySelector('#oracle-title');
    const question = title.textContent;
    const fortune = oracle.querySelector('#fortune');
    const fact = oracle.querySelector('.fact');
    const again = oracle.querySelector('#again');
    const meter = oracle.querySelector('.roll-meter');
    async function predict() {
        if (again.disabled) return;
        if (!oracle.open) oracle.showModal();
        again.disabled = true;
        fact.hidden = true;
        title.textContent = question;
        oracle.classList.add('drawing');
        fortune.textContent = '猫咪正在翻日历、数脚印、掷骰子…';
        try {
            const [response] = await Promise.all([
                fetch(oracle.dataset.url, { signal, cache: 'no-store', mode: 'same-origin' }),
                new Promise(resolve => setTimeout(resolve, 480)),
            ]);
            if (!response.ok) throw new Error();
            const result = await response.json();
            if (!result.date) {
                title.textContent = '还没有下一场排班';
                fortune.textContent = '日历还是空白的，等排好班再来抽签吧。';
                again.textContent = '再看一次';
                return;
            }
            title.textContent = result.verdict;
            fortune.textContent = result.fortune;
            oracle.querySelector('#oracle-date').textContent = result.date + ' · ' + result.weekday;
            oracle.querySelector('#oracle-speakers').textContent = result.presenters.join('、') + ' 主讲';
            oracle.querySelector('#chance').textContent = result.chance + '%';
            oracle.querySelector('#roll').textContent = result.roll;
            meter.style.setProperty('--chance', result.chance + '%');
            meter.style.setProperty('--roll', result.roll + '%');
            oracle.querySelector('#oracle-rule').textContent = '掷出 1 至 ' + result.chance + ' 点为开会签，其余为休会签。';
            oracle.querySelector('#oracle-history').textContent = result.observed
                ? `过去 ${result.observed} 个完整周有 ${result.active} 周排班，按 ${result.base}% 起算。`
                : `暂无完整周记录，按 ${result.base}% 起算。`;
            const floor = result.base + result.adjustment < result.chance ? `，最低 ${result.chance}%` : '';
            oracle.querySelector('#oracle-calendar').textContent = result.calendar
                + (result.adjustment ? `，减 ${Math.abs(result.adjustment)} 个百分点${floor}。` : '，概率不变。');
            fact.hidden = false;
            again.textContent = '再抽一签 ↻';
        } catch {
            if (signal.aborted) return;
            title.textContent = '暂时读不到排班';
            fortune.textContent = '请稍后再试。';
            again.textContent = '重新抽签';
        } finally {
            oracle.classList.remove('drawing');
            again.disabled = false;
        }
    }
    document.getElementById('predict').addEventListener('click', predict);
    again.addEventListener('click', predict);
    oracle.querySelector('.close-oracle').addEventListener('click', () => oracle.close());
    oracle.addEventListener('click', event => {
        const box = oracle.getBoundingClientRect();
        if (event.target === oracle && (event.clientX < box.left || event.clientX > box.right ||
            event.clientY < box.top || event.clientY > box.bottom)) oracle.close();
    });
}

function mountWorks(works, saved) {
    const search = works.querySelector('input');
    const papers = works.querySelectorAll('.work');
    const criteria = {year: saved?.year || '', topic: saved?.topic || ''};
    if (saved) search.value = saved.search;
    function filterWorks() {
        const term = search.value.trim().toLowerCase();
        let count = 0;
        for (const paper of papers) {
            paper.hidden = Object.entries(criteria).some(([key, value]) =>
                value && value !== paper.dataset[key]) || !paper.textContent.toLowerCase().includes(term);
            if (!paper.hidden) count++;
        }
        works.querySelector('#pub-count').textContent = count;
        works.querySelector('.empty').hidden = count > 0;
    }
    for (const key of Object.keys(criteria)) {
        const buttons = works.querySelectorAll(`button[data-${key}]`);
        if (criteria[key] && ![...buttons].some(button => button.dataset[key] === criteria[key])) criteria[key] = '';
        buttons.forEach(button => button.setAttribute('aria-pressed', button.dataset[key] === criteria[key]));
        buttons.forEach(button => button.addEventListener('click', () => {
            buttons.forEach(item => item.setAttribute('aria-pressed', item === button));
            criteria[key] = button.dataset[key];
            filterWorks();
        }));
    }
    search.addEventListener('input', filterWorks);
    works.querySelector('.pub-tools').hidden = false;
    works.querySelector('.topic-filters').hidden = false;
    filterWorks();
}

function mountAdminList(list) {
    const tools = list.querySelector('.admin-filters');
    const search = tools.querySelector('input');
    const buttons = tools.querySelectorAll('[data-status]');
    const records = [...list.querySelectorAll('.admin-record')];
    if (!records.length) return;
    let status = '';
    function filter() {
        const term = search.value.trim().toLowerCase();
        records.forEach(record => {
            record.hidden = (status && record.dataset.state !== status)
                || !record.textContent.toLowerCase().includes(term);
        });
        list.querySelector('.no-match').hidden = records.some(record => !record.hidden);
    }
    buttons.forEach(button => button.addEventListener('click', () => {
        status = button.dataset.status;
        buttons.forEach(other => other.setAttribute('aria-pressed', other === button));
        filter();
    }));
    search.addEventListener('input', filter);
    tools.hidden = false;
}

function mountPage(signal, saved) {
    const adminList = document.querySelector('[data-admin-list]');
    if (adminList) mountAdminList(adminList);
    const list = document.querySelector('[data-list]');
    if (list?.querySelector('#speaker')) mountList(list, saved);
    document.querySelectorAll('.pixel-picker').forEach(picker => enhancePicker(picker, signal));
    const strip = document.querySelector('.history-strip');
    if (strip) mountChronicle(strip, saved?.week);
    const oracle = document.getElementById('oracle');
    if (oracle) mountOracle(oracle, signal);
    const works = document.getElementById('publications');
    if (works) mountWorks(works, saved);
}

enableNavigation(mountPage);
