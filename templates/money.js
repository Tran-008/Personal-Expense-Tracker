/* Shows thousands separators while you type (10250 -> 10,250). The server also accepts plain numbers,
   so everything still works if this file doesn't load. */
(function () {
  var india = document.documentElement.getAttribute("data-group") !== "intl";
  function group(w) {
    if (india && w.length > 3) {
      return w.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + w.slice(-3);
    }
    return w.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }
  function fmt(v) {
    v = v.replace(/[^0-9.]/g, "");
    var p = v.split("."), w = p[0].replace(/^0+(?=\d)/, "");
    return group(w) + (p.length > 1 ? "." + p.slice(1).join("").slice(0, 2) : "");
  }
  function onInput(e) {
    var el = e.target, left = el.value.slice(0, el.selectionStart || 0).replace(/[^0-9.]/g, "").length;
    var nv = fmt(el.value);
    if (nv === el.value) return;
    el.value = nv;
    var seen = 0, i = 0;
    while (i < nv.length && seen < left) { if (/[0-9.]/.test(nv.charAt(i))) seen++; i++; }
    try { el.setSelectionRange(i, i); } catch (x) {}
  }
  var inputs = document.querySelectorAll("input[data-money]");
  for (var k = 0; k < inputs.length; k++) {
    inputs[k].addEventListener("input", onInput);
    if (inputs[k].value) inputs[k].value = fmt(inputs[k].value);
  }
})();

/* Instant opens: a service worker keeps pages on the phone (web only; the phone apps are already local). */
if ("serviceWorker" in navigator && document.documentElement.getAttribute("data-sw")) {
  window.addEventListener("load", function () {
    navigator.serviceWorker.register("/sw.js").then(function (r) {
      return navigator.serviceWorker.ready.then(function (reg) { if (reg.active) reg.active.postMessage("warm"); });
    }).catch(function () {});
  });
}
