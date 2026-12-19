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
