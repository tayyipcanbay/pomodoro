// "Save as PDF" on a note = the browser's own print-to-PDF, which renders the math and code exactly
// as shown. Foldable solution/hint boxes are opened for the print, then put back as they were.
// The print uses static fonts ("Newsreader Print", see app.css) so the PDF keeps real, searchable text; they are
// loaded in the background here, so Cmd+P works too, and awaited before the button prints.
"use strict";
(() => {
  const PRINT_FONTS = ['400 1em "Newsreader Print"', '500 1em "Newsreader Print"', '600 1em "Newsreader Print"',
                       'italic 400 1em "Newsreader Print"', '1em "STIX Two Math Web"'];
  let ready = null;
  const loadFonts = () => {
    if (!ready) {
      ready = document.fonts && document.fonts.load
        ? Promise.all(PRINT_FONTS.map((f) => document.fonts.load(f).catch(() => null)))
        : Promise.resolve();
    }
    return ready;
  };
  const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 1500));
  idle(loadFonts);

  const btn = document.getElementById("pdfbtn");
  if (btn) {
    btn.addEventListener("click", () => {
      // Wait for the fonts, but never more than 3 s: a slow network shouldn't make the button feel broken.
      Promise.race([loadFonts(), new Promise((r) => setTimeout(r, 3000))]).then(() => window.print());
    });
  }

  let reclose = [];
  window.addEventListener("beforeprint", () => {
    reclose = [...document.querySelectorAll("details.callout:not([open])")];
    reclose.forEach((d) => { d.open = true; });
  });
  window.addEventListener("afterprint", () => {
    reclose.forEach((d) => { d.open = false; });
    reclose = [];
  });
})();
