'use strict';

export function enhancePicker(picker, signal) {
    const select = picker.querySelector('select');
    if (!select.options.length) return;
    const button = picker.querySelector('.picker-toggle');
    const label = button.querySelector('span');
    const list = picker.querySelector('[role="listbox"]');
    const choices = Array.from(select.options, (option, index) => {
        const item = document.createElement('div');
        item.setAttribute('role', 'option');
        item.id = select.id + '-option-' + index;
        item.textContent = option.text;
        if (select.id === 'category') {
            item.dataset.category = option.value;
            if (option.dataset.tone) item.dataset.tone = option.dataset.tone;
        }
        item.addEventListener('pointermove', event => {
            if (event.pointerType === 'mouse') highlight(index, false);
        });
        item.addEventListener('click', () => choose(index));
        list.append(item);
        return item;
    });
    let active = select.selectedIndex;
    let prefix = '';
    let timer;

    function sync() {
        label.textContent = select.selectedOptions[0].text;
        button.title = label.textContent;
        choices.forEach((item, index) => item.setAttribute('aria-selected', index === select.selectedIndex));
        if (!list.hidden) highlight(select.selectedIndex);
    }

    // Keep focus on the combobox. Arrowing through the options doesn't filter the page.
    function highlight(index, scroll = true) {
        choices[active].classList.remove('active');
        active = Math.max(0, Math.min(choices.length - 1, index));
        const item = choices[active];
        item.classList.add('active');
        button.setAttribute('aria-activedescendant', item.id);
        if (!scroll) return;

        const top = item.offsetTop;
        const bottom = top + item.offsetHeight;
        if (top < list.scrollTop) list.scrollTop = top;
        if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
    }

    function place() {
        if (list.hidden) return;
        const rect = button.getBoundingClientRect();
        const below = window.innerHeight - rect.bottom;
        const header = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--nav-height')) || 0;
        const spaceAbove = rect.top - header;
        const above = below < list.scrollHeight + 24 && spaceAbove > below;
        list.classList.toggle('above', above);
        list.style.setProperty('--picker-space', Math.max(56, (above ? spaceAbove : below) - 20) + 'px');
        list.style.right = Math.min(0, rect.right - list.offsetWidth - 10) + 'px';
    }

    function open() {
        button.focus({ preventScroll: true });
        list.hidden = false;
        button.setAttribute('aria-expanded', 'true');
        place();
        highlight(select.selectedIndex);
    }

    function close() {
        list.hidden = true;
        button.setAttribute('aria-expanded', 'false');
        button.removeAttribute('aria-activedescendant');
        prefix = '';
        clearTimeout(timer);
    }

    function choose(index) {
        close();
        select.selectedIndex = index;
        select.dispatchEvent(new Event('change', { bubbles: true }));
        button.focus({ preventScroll: true });
    }

    button.addEventListener('click', () => list.hidden ? open() : close());
    picker.addEventListener('keydown', event => {
        if (event.isComposing || event.ctrlKey || event.metaKey) return;
        const key = event.key;
        if (key === 'Tab' || key === 'Escape') {
            if (!list.hidden) button.focus({ preventScroll: true });
            close();
            return;
        }
        if (key === 'Enter' || key === ' ') {
            event.preventDefault();
            if (list.hidden) open();
            else choose(active);
        } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(key)) {
            event.preventDefault();
            const wasClosed = list.hidden;
            if (wasClosed) open();
            if (key === 'Home') highlight(0);
            else if (key === 'End') highlight(choices.length - 1);
            else if (!wasClosed) highlight(active + (key === 'ArrowDown' ? 1 : -1));
        } else if (key.length === 1 && !event.altKey) {
            if (list.hidden) open();
            prefix += key.toLowerCase();
            clearTimeout(timer);
            timer = setTimeout(() => { prefix = ''; }, 700);
            const match = choices.findIndex(item => item.textContent.toLowerCase().startsWith(prefix));
            if (match !== -1) highlight(match);
        }
    });
    const outside = event => {
        if (!list.hidden && !picker.contains(event.target)) close();
    };
    document.addEventListener('pointerdown', outside, { signal });
    document.addEventListener('focusin', outside, { signal });
    window.addEventListener('resize', place, { signal });
    window.addEventListener('pageshow', sync, { signal });
    select.addEventListener('change', sync);
    select.form?.addEventListener('reset', () => requestAnimationFrame(sync));
    sync();
    for (const fieldLabel of Array.from(select.labels)) fieldLabel.htmlFor = button.id;
    select.hidden = true;
    button.hidden = false;
}
