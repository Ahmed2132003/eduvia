/* Eduvia theme: loaded synchronously in <head>, before any stylesheet,
   so data-theme is set before first paint (no flash of the wrong theme). */
(function () {
    'use strict';

    var KEY = 'eduvia-theme';
    var root = document.documentElement;

    function read() {
        try {
            var value = window.localStorage.getItem(KEY);
            return value === 'light' || value === 'dark' ? value : null;
        } catch (e) {
            return null; // storage blocked or unavailable
        }
    }

    function write(value) {
        try {
            window.localStorage.setItem(KEY, value);
        } catch (e) {
            /* not persisted; the theme still changes for this page view */
        }
    }

    function current() {
        return root.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
    }

    // aria-pressed="true" means "dark mode is on"
    function syncButtons() {
        var pressed = current() === 'dark' ? 'true' : 'false';
        var buttons = document.querySelectorAll('[data-theme-toggle]');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].setAttribute('aria-pressed', pressed);
        }
    }

    function apply(theme, persist) {
        root.setAttribute('data-theme', theme === 'light' ? 'light' : 'dark');
        if (persist) {
            write(theme === 'light' ? 'light' : 'dark');
        }
        syncButtons();
    }

    // Runs immediately: stored choice, otherwise dark. Nothing is written yet.
    apply(read() || 'dark', false);

    window.EduviaTheme = {
        get: current,
        set: function (theme) {
            apply(theme, true);
            return current();
        },
        toggle: function () {
            apply(current() === 'dark' ? 'light' : 'dark', true);
            return current();
        }
    };

    // Delegated, so it works whenever the button is parsed
    document.addEventListener('click', function (event) {
        var target = event.target;
        var button = target && target.closest ? target.closest('[data-theme-toggle]') : null;
        if (button) {
            window.EduviaTheme.toggle();
        }
    });

    // The button does not exist yet while this script runs in <head>
    document.addEventListener('DOMContentLoaded', syncButtons);

    // Keep other open tabs in step
    window.addEventListener('storage', function (event) {
        if (event.key === KEY || event.key === null) {
            apply(read() || 'dark', false);
        }
    });
})();

/* Topbar: scrolled state + mobile drawer */
(function () {
    'use strict';

    function init() {
        var header = document.querySelector('.site-header');
        if (!header) return;

        function onScroll() {
            header.classList.toggle('is-scrolled', window.scrollY > 8);
        }
        onScroll();
        window.addEventListener('scroll', onScroll, { passive: true });

        var toggle = header.querySelector('[data-topbar-toggle]');
        var drawer = document.getElementById('site-drawer');
        if (!toggle || !drawer) return;

        function setOpen(open) {
            header.classList.toggle('is-open', open);
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        }

        toggle.addEventListener('click', function (e) {
            var open = toggle.getAttribute('aria-expanded') !== 'true';
            setOpen(open);
            // Keyboard activation (detail === 0): move into the drawer so Tab continues from there
            var first = drawer.querySelector('a');
            if (open && e.detail === 0 && first) first.focus();
        });

        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && header.classList.contains('is-open')) {
                setOpen(false);
                toggle.focus();
            }
        });

        document.addEventListener('click', function (e) {
            if (header.classList.contains('is-open') && !header.contains(e.target)) setOpen(false);
        });

        drawer.addEventListener('click', function (e) {
            if (e.target.closest('a')) setOpen(false);
        });

        var desktop = window.matchMedia('(min-width: 87.5em)');
        var onChange = function (e) { if (e.matches) setOpen(false); };
        if (desktop.addEventListener) desktop.addEventListener('change', onChange);
        else desktop.addListener(onChange);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
