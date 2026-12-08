// Runs synchronously in <head> (classic script, so it blocks first paint) to avoid a flash of the light theme when dark is stored.
// Same key and values as the `store`/applyTheme code in main.js: localStorage 'git-theme' is 'dark' or 'light'.
try { document.documentElement.dataset.theme = localStorage.getItem('git-theme') === 'dark' ? 'dark' : 'light'; } catch (e) { document.documentElement.dataset.theme = 'light'; }
