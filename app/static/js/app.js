/* PostaFlow shared behaviour (CSP-compatible: no inline handlers).
 *   data-confirm="Message"  on a <form>: ask before submitting
 *   data-autosubmit         on a <select>/<input>: submit its form on change
 *   data-print              on a button: open the print dialog
 *   data-once               on a submit button: disable after the first submit
 */
(function () {
  "use strict";
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute && form.getAttribute("data-confirm");
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    var buttons = form.querySelectorAll("[data-once]");
    for (var i = 0; i < buttons.length; i++) {
      (function (button) {
        window.setTimeout(function () { button.disabled = true; }, 0);
      })(buttons[i]);
    }
  });
  document.addEventListener("change", function (event) {
    var field = event.target;
    if (field.hasAttribute && field.hasAttribute("data-autosubmit") && field.form) {
      if (typeof field.form.requestSubmit === "function") {
        field.form.requestSubmit();
      } else {
        field.form.submit();
      }
    }
  });
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest ? event.target.closest("[data-print]") : null;
    if (trigger) {
      event.preventDefault();
      window.print();
    }
  });
})();
