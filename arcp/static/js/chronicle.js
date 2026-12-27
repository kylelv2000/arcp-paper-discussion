'use strict';

export function mountChronicle(historyStrip, weekStart) {
    const panel = historyStrip.querySelector('.month-panel');
    const [previous, next] = panel.querySelectorAll('button');
    const grid = panel.querySelector('.month-days');
    const weeks = Array.from(historyStrip.querySelectorAll('.week'));
    const first = historyStrip.dataset.from;
    const last = historyStrip.dataset.until;
    // Use calendar dates as written by the server, independent of the reader's time zone.
    const iso = date => date.toISOString().slice(0, 10);
    const byDay = new Map();
    for (const row of document.querySelectorAll('.archive-year .paper-row')) {
        const day = row.querySelector('time').dateTime;
        if (!byDay.has(day)) byDay.set(day, []);
        byDay.get(day).push(row);
    }

    // One slice per paper, in the same order as the links for that date.
    function dayColors(papers) {
        const colors = document.createElement('span');
        colors.className = 'day-colors';
        colors.setAttribute('aria-hidden', 'true');
        for (const paper of papers) {
            const slice = document.createElement('i');
            slice.className = 'paper-color';
            slice.dataset.category = paper.dataset.category;
            slice.dataset.tone = paper.dataset.tone;
            colors.append(slice);
        }
        return colors;
    }

    let currentMonth;
    let selected;
    function renderMonth(day) {
        currentMonth = new Date(day.slice(0, 7) + '-01T00:00:00Z');
        const year = currentMonth.getUTCFullYear();
        const month = currentMonth.getUTCMonth();
        const key = day.slice(0, 7);
        panel.querySelector('strong').textContent = year + ' 年 ' + (month + 1) + ' 月';
        previous.disabled = key <= first.slice(0, 7);
        next.disabled = key >= last.slice(0, 7);
        grid.replaceChildren();
        const offset = (currentMonth.getUTCDay() + 6) % 7;
        const cursor = new Date(currentMonth);
        cursor.setUTCDate(1 - offset);
        // Include adjacent days to keep a selected week together across month/year boundaries.
        const following = new Date(currentMonth);
        following.setUTCMonth(month + 1);
        while (cursor < following || cursor.getUTCDay() !== 1) {
            const date = iso(cursor);
            const papers = byDay.get(date);
            const inRange = date >= first && date <= last;
            const inWeek = selected && date >= selected.dataset.start && date <= selected.dataset.end;
            const cell = document.createElement(papers ? 'a' : 'span');
            cell.textContent = cursor.getUTCDate();
            cell.classList.toggle('selected', Boolean(inWeek));
            cell.classList.toggle('outside', !inRange);
            cell.classList.toggle('adjacent', !date.startsWith(key));
            if (papers) {
                cell.href = '#' + papers[0].id;
                cell.append(dayColors(papers));
            }
            const label = papers ? papers.map(p => p.dataset.speaker + '（' + p.dataset.category + '）').join('、')
                                 : inRange ? '无排期' : '未归档';
            cell.title = date + ' · ' + label;
            cell.setAttribute('aria-label', cell.title);
            grid.append(cell);
            cursor.setUTCDate(cursor.getUTCDate() + 1);
        }
    }

    function selectWeek(button) {
        selected?.setAttribute('aria-pressed', 'false');
        if (selected) selected.tabIndex = -1;
        selected = button;
        button.setAttribute('aria-pressed', 'true');
        button.tabIndex = 0;
        renderMonth(button.dataset.anchor);
    }

    function changeMonth(step) {
        currentMonth.setUTCMonth(currentMonth.getUTCMonth() + step);
        const key = iso(currentMonth).slice(0, 7);
        const button = weeks.find(week => week.dataset.anchor.startsWith(key));
        if (button) selectWeek(button);
        else renderMonth(key);
    }

    previous.addEventListener('click', () => changeMonth(-1));
    next.addEventListener('click', () => changeMonth(1));
    weeks.forEach((week, i) => {
        week.tabIndex = -1;
        week.addEventListener('click', () => selectWeek(week));
        week.addEventListener('keydown', event => {
            const position = {ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: weeks.length - 1}[event.key];
            if (position === undefined) return;
            event.preventDefault();
            const target = weeks[position];
            if (!target) return;
            selectWeek(target);
            target.focus();
        });
    });
    panel.hidden = false;
    const saved = weeks.find(week => week.dataset.start === weekStart);
    selectWeek(saved || weeks.at(-1));
    if (!saved && !iso(currentMonth).startsWith(last.slice(0, 7))) renderMonth(last);
}
