// Progressive enhancement only: without this script the buttons are plain links to the form pages.
// With it, a choice swaps the content of <main> without a full reload and keeps the address and the Back button working.
(function () {
  if (!window.fetch || !window.history || !history.pushState || !window.DOMParser) return;
  var main = document.querySelector("main.site-main");
  if (!main) return;

  function isIntakeLink(el) {
    return el && el.closest && el.closest("a[data-intake-screen], a[data-intake-back]");
  }

  function show(url, push) {
    return fetch(url, { credentials: "same-origin" })
      .then(function (res) { if (!res.ok) throw new Error("status " + res.status); return res.text(); })
      .then(function (text) {
        var doc = new DOMParser().parseFromString(text, "text/html");
        var next = doc.querySelector("main.site-main");
        if (!next) throw new Error("no main");
        main.innerHTML = next.innerHTML;
        document.title = doc.title;
        if (push) history.pushState({ intake: true }, "", url);
        window.scrollTo(0, 0);
        var heading = main.querySelector("h2");
        if (heading) { heading.setAttribute("tabindex", "-1"); heading.focus(); }
      });
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = isIntakeLink(event.target);
    if (!link) return;
    event.preventDefault();
    show(link.href, true).catch(function () { window.location.href = link.href; });
  });

  window.addEventListener("popstate", function () {
    show(window.location.href, false).catch(function () { window.location.reload(); });
  });
})();
