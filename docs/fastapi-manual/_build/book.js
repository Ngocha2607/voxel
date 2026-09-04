(function () {
  "use strict";

  var rail = document.getElementById("rail");
  var toggle = document.getElementById("railToggle");
  var filter = document.getElementById("filter");
  var items = Array.prototype.slice.call(document.querySelectorAll(".nav-item"));

  /* --- Mục lục: đánh dấu chương đang đọc --- */
  var byId = {};
  items.forEach(function (li) {
    var link = li.querySelector(".nav-link");
    if (link) byId[link.getAttribute("href").slice(1)] = li;
  });

  var current = null;
  function setActive(id) {
    if (!byId[id] || current === id) return;
    if (current && byId[current]) byId[current].classList.remove("is-active");
    byId[id].classList.add("is-active");
    current = id;
    var link = byId[id].querySelector(".nav-link");
    if (link && rail) {
      var top = link.offsetTop;
      var nav = rail.querySelector(".nav");
      if (nav && (top < nav.scrollTop || top > nav.scrollTop + nav.clientHeight - 80)) {
        nav.scrollTop = top - nav.clientHeight / 3;
      }
    }
  }

  var chapters = Array.prototype.slice.call(document.querySelectorAll(".chapter"));
  if ("IntersectionObserver" in window) {
    var visible = {};
    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (e) {
          visible[e.target.id] = e.isIntersecting;
        });
        for (var i = 0; i < chapters.length; i++) {
          if (visible[chapters[i].id]) {
            setActive(chapters[i].id);
            break;
          }
        }
      },
      { rootMargin: "-10% 0px -70% 0px", threshold: 0 }
    );
    chapters.forEach(function (c) {
      io.observe(c);
    });
  }
  if (chapters.length) setActive(location.hash ? location.hash.slice(1) : chapters[0].id);

  /* --- Lọc chương --- */
  function fold(s) {
    return s
      .toLowerCase()
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .replace(/đ/g, "d");
  }

  if (filter) {
    filter.addEventListener("input", function () {
      var q = fold(filter.value.trim());
      items.forEach(function (li) {
        var hay = li.getAttribute("data-search") || "";
        li.style.display = !q || hay.indexOf(q) !== -1 ? "" : "none";
      });
      document.querySelectorAll(".nav-part").forEach(function (p) {
        p.style.display = q ? "none" : "";
      });
    });
  }

  /* --- Chép mã --- */
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest(".copy") : null;
    if (!btn) return;
    var pre = btn.parentNode.querySelector("pre");
    if (!pre) return;
    var text = pre.innerText;
    var done = function (ok) {
      btn.textContent = ok ? "đã chép" : "lỗi";
      setTimeout(function () {
        btn.textContent = "chép";
      }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        function () {
          done(true);
        },
        function () {
          done(false);
        }
      );
    } else {
      var ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (e) {
        ok = false;
      }
      document.body.removeChild(ta);
      done(ok);
    }
  });

  /* --- Mục lục trên màn hình hẹp --- */
  if (toggle && rail) {
    toggle.addEventListener("click", function () {
      rail.classList.toggle("is-open");
    });
    rail.addEventListener("click", function (ev) {
      if (ev.target.tagName === "A" && window.matchMedia("(max-width: 1000px)").matches) {
        rail.classList.remove("is-open");
      }
    });
  }
})();
