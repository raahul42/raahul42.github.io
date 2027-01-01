/* Musings dropdown, shared by all pages: the top bar and the home page button.
   Opens on hover (mouse only), tap, Enter, Space or the down arrow.
   Closes on Escape, a tap outside, or when the focus leaves it. */
const sideMenu = window.matchMedia('(max-width: 700px)');

function setDropdown(box, open) {
    const trigger = box.querySelector('.dropdown-trigger');
    const menu = box.querySelector('.dropdown-menu');
    const hero = box.closest('.header');
    if (open) {
        document.querySelectorAll('.dropdown.open').forEach(d => { if (d !== box) setDropdown(d, false); });
        if (hero) {
            // stay inside the hero and the screen, and clear of the top bar
            const t = trigger.getBoundingClientRect();
            const above = t.top - document.getElementById('navbar').offsetHeight;
            const below = Math.min(hero.getBoundingClientRect().bottom, window.innerHeight) - t.bottom;
            menu.classList.toggle('up', below < menu.offsetHeight + 16 && above > below);
        }
    }
    box.classList.toggle('open', open);
    box.pinned = false;
    trigger.setAttribute('aria-expanded', open);
}

// On Finance, AI and Privacy the list starts open in the phone side menu.
function closeDropdowns() {
    document.querySelectorAll('.dropdown').forEach(d =>
        setDropdown(d, sideMenu.matches && d.classList.contains('current')));
}

document.querySelectorAll('.dropdown').forEach(box => {
    const trigger = box.querySelector('.dropdown-trigger');
    const links = [...box.querySelectorAll('.dropdown-menu a')];
    const inSideMenu = () => sideMenu.matches && box.closest('#navLinks');
    const isOpen = () => box.classList.contains('open');
    let leaveTimer;

    box.addEventListener('pointerenter', e => {
        clearTimeout(leaveTimer);
        if (e.pointerType === 'mouse' && !inSideMenu() && !isOpen()) {
            setDropdown(box, true);
            box.hovered = true;
        }
    });

    box.addEventListener('pointerleave', e => {
        if (e.pointerType !== 'mouse' || inSideMenu()) return;
        leaveTimer = setTimeout(() => { if (!box.pinned) setDropdown(box, false); }, 200);
    });

    // a click on a list that the mouse already opened keeps it open
    trigger.addEventListener('click', () => {
        const keep = isOpen() && box.hovered;
        box.hovered = false;
        setDropdown(box, keep || !isOpen());
        box.pinned = isOpen();
    });

    box.addEventListener('keydown', e => {
        if (e.key === 'Escape' && isOpen()) {
            setDropdown(box, false);
            trigger.focus();
        } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            if (!isOpen()) setDropdown(box, true);
            const step = e.key === 'ArrowDown' ? 1 : -1;
            const at = links.indexOf(document.activeElement);
            const next = at < 0 ? (step > 0 ? 0 : links.length - 1) : (at + step + links.length) % links.length;
            links[next].focus();
        }
    });

    box.addEventListener('focusout', e => {
        if (e.relatedTarget && !box.contains(e.relatedTarget) && !inSideMenu()) setDropdown(box, false);
    });
});

document.addEventListener('click', e => {
    document.querySelectorAll('.dropdown.open').forEach(d => {
        if (!d.contains(e.target) && !(sideMenu.matches && d.closest('#navLinks'))) setDropdown(d, false);
    });
});

sideMenu.addEventListener('change', closeDropdowns);
closeDropdowns();
