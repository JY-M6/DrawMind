/* evidence.js —— 原图证据视图（C 岗位）
 *
 * 职责：把 OCR 文字块（或示例图纸自带标注）按原图像素画到图纸上，
 *       支持缩放、平移、点选与列表联动，用于回看字段/文字块的原始证据。
 *
 * 约定：
 *   1. 坐标只认原图像素，页面缩放与设备像素比不参与换算；
 *   2. 四点顺序不做假设，渲染前按几何位置归一化为左上起始顺时针；
 *   3. confidence 缺失显示「未提供」，不填默认值；
 *   4. 本模块只负责显示与定位，不推断字段归属、不修改任何结果数据。
 */
(function (global) {
  "use strict";

  var NS = "http://www.w3.org/2000/svg";
  var LINE_WIDTH = 2;      // 屏幕像素线宽，按缩放反算
  var HIT_WIDTH = 14;      // 命中区域宽度，便于小字块点选
  var MIN_RATIO = 0.25;    // 相对适宽的最小倍率
  var MAX_RATIO = 40;

  function clamp(value, lo, hi) {
    return Math.min(Math.max(value, lo), hi);
  }

  function svgEl(tag, attrs, parent) {
    var node = document.createElementNS(NS, tag);
    if (attrs) {
      for (var key in attrs) {
        if (Object.prototype.hasOwnProperty.call(attrs, key) && attrs[key] !== null) {
          node.setAttribute(key, attrs[key]);
        }
      }
    }
    if (parent) parent.appendChild(node);
    return node;
  }

  /* 四点归一化：按围绕中心的方位角排成环，再旋转到「最上、其次最左」的顶点起始。
     不能按 x+y / y-x 取极值：菱形或存在并列时会把同一顶点取两次、丢掉另一个顶点，
     证据框会退化成三角或一条线。输出保证四个独立顶点各出现一次。 */
  function normalizeQuad(points) {
    var pts = (points || []).map(function (p) {
      return { x: Number(p.x), y: Number(p.y) };
    }).filter(function (p) {
      return isFinite(p.x) && isFinite(p.y);
    });
    if (pts.length !== 4) return pts;

    var cx = 0;
    var cy = 0;
    pts.forEach(function (p) { cx += p.x; cy += p.y; });
    cx /= 4;
    cy /= 4;

    var ordered = pts.slice().sort(function (a, b) {
      return Math.atan2(a.y - cy, a.x - cx) - Math.atan2(b.y - cy, b.x - cx);
    });

    var start = 0;
    for (var i = 1; i < ordered.length; i++) {
      var best = ordered[start];
      var cur = ordered[i];
      if (cur.y < best.y - 1e-9 ||
          (Math.abs(cur.y - best.y) <= 1e-9 && cur.x < best.x)) {
        start = i;
      }
    }
    return ordered.slice(start).concat(ordered.slice(0, start));
  }

  function polygonArea(quad) {
    var area = 0;
    for (var i = 0; i < quad.length; i++) {
      var a = quad[i], b = quad[(i + 1) % quad.length];
      area += a.x * b.y - b.x * a.y;
    }
    return Math.abs(area) / 2;
  }

  /* 兼容矩形与四点两种输入：{left,top,width,height} 或 {polygon:[...]}。
     退化四点（重复点/共线/面积≈0）视为无效，不画框，避免伪造证据。 */
  function toQuad(item) {
    if (item && item.polygon && item.polygon.length >= 3) {
      var quad = normalizeQuad(item.polygon);
      if (quad.length < 3) return [];
      var distinct = {};
      quad.forEach(function (pt) { distinct[pt.x + "," + pt.y] = 1; });
      // 契约要求四点；缺角/重复点（剩 3 个不同点）视为无效，不画成三角形
      var required = item.polygon.length >= 4 ? 4 : 3;
      if (Object.keys(distinct).length < required || polygonArea(quad) <= 0.5) return [];
      return quad;
    }
    var l = Number(item && item.left) || 0;
    var t = Number(item && item.top) || 0;
    var w = Number(item && item.width) || 0;
    var h = Number(item && item.height) || 0;
    if (!w || !h) return [];
    return [{ x: l, y: t }, { x: l + w, y: t }, { x: l + w, y: t + h }, { x: l, y: t + h }];
  }

  function pointsAttr(quad) {
    return quad.map(function (p) { return p.x + "," + p.y; }).join(" ");
  }

  function boundsOf(quad) {
    var xs = [], ys = [];
    quad.forEach(function (p) { xs.push(p.x); ys.push(p.y); });
    return { x0: Math.min.apply(null, xs), y0: Math.min.apply(null, ys),
             x1: Math.max.apply(null, xs), y1: Math.max.apply(null, ys) };
  }

  function formatConfidence(value) {
    if (value === null || value === undefined || value === "") return "未提供";
    var num = Number(value);
    return isFinite(num) ? num.toFixed(2) : "未提供";
  }

  function Viewer(options) {
    this.viewport = options.viewport;
    this.stage = options.stage;
    this.image = options.image;
    this.svg = options.svg;
    this.tip = options.tip;
    this.onSelect = options.onSelect || function () {};
    this.onViewChange = options.onViewChange || function () {};
    this.onRegion = options.onRegion || function () {};
    this.regionMode = false;
    this.regionStart = null;
    this.width = 0;
    this.height = 0;
    this.items = [];
    this.shapes = [];
    this.selected = -1;
    this.view = { scale: 1, tx: 0, ty: 0, fit: 1 };
    this.drag = null;
    this.pointer = null;
    this.groups = {};
    var self = this;
    ["base", "hint", "select", "hit", "review", "region"].forEach(function (name) {
      self.groups[name] = svgEl("g", { "class": "ev-layer ev-layer--" + name }, self.svg);
    });
    this._bind();
  }

  Viewer.prototype.loadImage = function (url, width, height) {
    var self = this;
    this.width = Number(width) || 0;
    this.height = Number(height) || 0;
    if (!this.width || !this.height) {
      this.image.removeAttribute("src");
      this.stage.style.width = "0px";
      this.stage.style.height = "0px";
      return;
    }
    this.stage.style.width = this.width + "px";
    this.stage.style.height = this.height + "px";
    this.svg.setAttribute("viewBox", "0 0 " + this.width + " " + this.height);
    this.svg.setAttribute("preserveAspectRatio", "none");
    this.image.onload = function () { self.fit(); };
    this.image.src = url;
  };

  /* items: [{ text, polygon|left/top/width/height, confidence }] */
  Viewer.prototype.setItems = function (items) {
    this.items = (items || []).map(function (item) {
      return { text: item.text || "", quad: toQuad(item), confidence: item.confidence };
    });
    this.selected = -1;
    this._render();
    this.fit();
    this.select(-1);
  };

  Viewer.prototype._render = function () {
    var self = this;
    this.groups.base.replaceChildren();
    this.groups.hint.replaceChildren();
    this.groups.select.replaceChildren();
    this.groups.hit.replaceChildren();
    this.groups.review.replaceChildren();
    this.shapes = [];
    this.items.forEach(function (item, index) {
      if (item.quad.length < 3) { self.shapes.push(null); return; }
      var attrs = { points: pointsAttr(item.quad), "data-index": index };
      var base = svgEl("polygon", Object.assign({ "class": "ev-box" }, attrs), self.groups.base);
      var hint = svgEl("polygon", Object.assign({ "class": "ev-box ev-box--hint" }, attrs), self.groups.hint);
      var pick = svgEl("polygon", Object.assign({ "class": "ev-box ev-box--select" }, attrs), self.groups.select);
      var hit = svgEl("polygon", Object.assign({ "class": "ev-hit", tabindex: "0", role: "button" }, attrs),
                      self.groups.hit);
      hit.setAttribute("aria-label", "文字块 " + (index + 1) + "：" + item.text +
                                     "，置信度 " + formatConfidence(item.confidence));
      hit.addEventListener("click", function (event) {
        if (self.drag && self.drag.moved) return;
        event.stopPropagation();
        self.select(index, true);
        self.onSelect(index);
      });
      hit.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          self.select(index, true);
          self.onSelect(index);
        }
      });
      hit.addEventListener("mouseenter", function () { self._hover(index, true); });
      hit.addEventListener("mouseleave", function () { self._hover(index, false); });
      self.shapes.push({ base: base, hint: hint, pick: pick });
    });
    this._readout();
  };

  Viewer.prototype._shape = function (index) {
    var shape = this.shapes[index];
    return shape || { base: null, hint: null, pick: null };
  };

  Viewer.prototype._hover = function (index, on) {
    var shape = this._shape(index);
    if (shape.base) shape.base.classList.toggle("is-hover", !!on);
    if (on) {
      this._showTip(index);
    } else {
      this._hideTip();
    }
  };

  Viewer.prototype._showTip = function (index) {
    if (!this.tip) return;
    var item = this.items[index];
    if (!item) return;
    this.tip.textContent = item.text + "　置信度 " + formatConfidence(item.confidence);
    this.tip.hidden = false;
    this._placeTip();
  };

  Viewer.prototype._hideTip = function () {
    if (this.tip) this.tip.hidden = true;
  };

  Viewer.prototype._placeTip = function () {
    if (!this.tip || this.tip.hidden || !this.pointer) return;
    var box = this.viewport.getBoundingClientRect();
    var x = this.pointer.clientX - box.left + 12;
    var y = this.pointer.clientY - box.top + 12;
    var w = this.tip.offsetWidth || 180;
    var h = this.tip.offsetHeight || 28;
    if (x + w > box.width - 4) x = Math.max(4, box.width - w - 4);
    if (y + h > box.height - 4) y = Math.max(4, box.height - h - 4);
    this.tip.style.left = x + "px";
    this.tip.style.top = y + "px";
  };

  /* 高亮：kind 为 "select"（选中）或 "hint"（按原文匹配到的候选） */
  Viewer.prototype.setHighlights = function (indexes, kind) {
    var list = indexes || [];
    this.shapes.forEach(function (shape, index) {
      if (!shape) return;
      if (kind === "select") shape.pick.classList.toggle("is-on", list.indexOf(index) >= 0);
      else shape.hint.classList.toggle("is-on", list.indexOf(index) >= 0);
    });
    return this;
  };

  Viewer.prototype.select = function (index, focus) {
    this.selected = index;
    this.setHighlights(index >= 0 ? [index] : [], "select");
    if (focus && index >= 0) this.zoomTo(index);
    return this;
  };

  /* ------------------------------------------------------------------ 视图 */
  Viewer.prototype._origin = function () {
    var box = this.viewport.getBoundingClientRect();
    return { left: box.left + this.viewport.clientLeft, top: box.top + this.viewport.clientTop,
             width: this.viewport.clientWidth, height: this.viewport.clientHeight };
  };

  Viewer.prototype.fit = function () {
    if (!this.width || !this.height) return this;
    var box = this._origin();
    if (!box.width || !box.height) return this;
    var scale = Math.min(box.width / this.width, box.height / this.height);
    this.view.fit = scale;
    this.view.scale = scale;
    this.view.tx = (box.width - this.width * scale) / 2;
    this.view.ty = (box.height - this.height * scale) / 2;
    return this._apply();
  };

  Viewer.prototype._apply = function () {
    var view = this.view;
    this.stage.style.transform =
      "translate(" + view.tx.toFixed(2) + "px," + view.ty.toFixed(2) + "px) scale(" + view.scale.toFixed(4) + ")";
    this.svg.style.setProperty("--ev-line", (LINE_WIDTH / view.scale).toFixed(3) + "px");
    this.svg.style.setProperty("--ev-hit", Math.max(HIT_WIDTH / view.scale, 4).toFixed(2) + "px");
    var info = this.getView();
    this.onViewChange(info);
    return this;
  };

  Viewer.prototype.getView = function () {
    return {
      scale: this.view.scale,
      fit: this.view.fit,
      ratio: this.view.fit ? this.view.scale / this.view.fit : 1,
      imageWidth: this.width,
      imageHeight: this.height,
    };
  };

  Viewer.prototype.screenToImage = function (clientX, clientY) {
    var box = this._origin();
    return { x: (clientX - box.left - this.view.tx) / this.view.scale,
             y: (clientY - box.top - this.view.ty) / this.view.scale };
  };

  Viewer.prototype.zoomBy = function (factor, point) {
    var box = this._origin();
    var px = point ? point.clientX - box.left : box.width / 2;
    var py = point ? point.clientY - box.top : box.height / 2;
    var from = this.view.scale;
    var to = clamp(from * factor, this.view.fit * MIN_RATIO, this.view.fit * MAX_RATIO);
    if (to === from) return this;
    this.view.tx = px - (px - this.view.tx) * (to / from);
    this.view.ty = py - (py - this.view.ty) * (to / from);
    this.view.scale = to;
    return this._apply();
  };

  Viewer.prototype.setZoomRatio = function (ratio) {
    var box = this._origin();
    var center = { x: box.width / 2, y: box.height / 2 };
    var point = { x: (center.x - this.view.tx) / this.view.scale,
                  y: (center.y - this.view.ty) / this.view.scale };
    this.view.scale = clamp(this.view.fit * ratio, this.view.fit * MIN_RATIO, this.view.fit * MAX_RATIO);
    this.view.tx = center.x - point.x * this.view.scale;
    this.view.ty = center.y - point.y * this.view.scale;
    return this._apply();
  };

  Viewer.prototype.zoomTo = function (index) {
    var item = this.items[index];
    if (!item || item.quad.length < 3) return this;
    return this._zoomToQuad(item.quad);
  };

  Viewer.prototype.showReviewedPolygon = function (points) {
    this.groups.review.replaceChildren();
    var quad = toQuad({ polygon: points });
    if (quad.length !== 4) return this;
    svgEl("polygon", { "class": "ev-box--manual", points: pointsAttr(quad) }, this.groups.review);
    return this._zoomToQuad(quad);
  };

  Viewer.prototype._zoomToQuad = function (quad) {
    var bound = boundsOf(quad);
    var box = this._origin();
    var spanX = Math.max(bound.x1 - bound.x0, 1);
    var spanY = Math.max(bound.y1 - bound.y0, 1);
    var scale = Math.min((box.width * 0.34) / spanX, (box.height * 0.34) / spanY);
    scale = clamp(scale, this.view.fit * MIN_RATIO, this.view.fit * 25);
    this.view.scale = scale;
    this.view.tx = box.width / 2 - ((bound.x0 + bound.x1) / 2) * scale;
    this.view.ty = box.height / 2 - ((bound.y0 + bound.y1) / 2) * scale;
    return this._apply();
  };

  Viewer.prototype._drawRegion = function (rect) {
    var g = this.groups.region;
    while (g.firstChild) { g.removeChild(g.firstChild); }
    if (!rect) return;
    var q = [{ x: rect.x0, y: rect.y0 }, { x: rect.x1, y: rect.y0 },
             { x: rect.x1, y: rect.y1 }, { x: rect.x0, y: rect.y1 }];
    svgEl("polygon", { "class": "ev-box--manual", points: pointsAttr(q) }, g);
  };

  Viewer.prototype.setRegionMode = function (on) {
    this.regionMode = !!on;
    this.viewport.classList.toggle("is-region-mode", this.regionMode);
    if (!this.regionMode) { this.regionStart = null; this._drawRegion(null); }
    return this;
  };

  Viewer.prototype.clearRegion = function () { this._drawRegion(null); return this; };

  Viewer.prototype._readout = function () {
    this.onViewChange(this.getView());
  };

  /* ---------------------------------------------------------------- 事件绑定 */
  Viewer.prototype._bind = function () {
    var self = this;
    var viewport = this.viewport;

    viewport.addEventListener("wheel", function (event) {
      event.preventDefault();
      self.zoomBy(event.deltaY < 0 ? 1.15 : 1 / 1.15, event);
    }, { passive: false });

    viewport.addEventListener("pointerdown", function (event) {
      if (event.button !== 0) return;
      viewport.focus();
      if (self.regionMode) {
        var start = self.screenToImage(event.clientX, event.clientY);
        self.regionStart = start;
        self._drawRegion(null);
        return;
      }
      self.drag = { x: event.clientX, y: event.clientY, tx: self.view.tx, ty: self.view.ty, moved: false };
    });

    window.addEventListener("pointermove", function (event) {
      self.pointer = { clientX: event.clientX, clientY: event.clientY };
      if (self.regionStart) {
        var pt = self.screenToImage(event.clientX, event.clientY);
        self._drawRegion({
          x0: Math.min(self.regionStart.x, pt.x), y0: Math.min(self.regionStart.y, pt.y),
          x1: Math.max(self.regionStart.x, pt.x), y1: Math.max(self.regionStart.y, pt.y),
        });
        return;
      }
      if (self.drag) {
        var dx = event.clientX - self.drag.x;
        var dy = event.clientY - self.drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) self.drag.moved = true;
        if (self.drag.moved) {
          viewport.classList.add("is-panning");
          self.view.tx = self.drag.tx + dx;
          self.view.ty = self.drag.ty + dy;
          self._apply();
          return;
        }
      }
      self._placeTip();
      self._readout();
    });

    window.addEventListener("pointerup", function (event) {
      if (self.regionStart) {
        var pt = self.screenToImage(event.clientX, event.clientY);
        var rect = {
          x0: Math.round(Math.min(self.regionStart.x, pt.x)), y0: Math.round(Math.min(self.regionStart.y, pt.y)),
          x1: Math.round(Math.max(self.regionStart.x, pt.x)), y1: Math.round(Math.max(self.regionStart.y, pt.y)),
        };
        self.regionStart = null;
        self._drawRegion(rect);
        if (rect.x1 - rect.x0 > 3 && rect.y1 - rect.y0 > 3) {
          self.onRegion({
            polygon: [{ x: rect.x0, y: rect.y0 }, { x: rect.x1, y: rect.y0 },
                      { x: rect.x1, y: rect.y1 }, { x: rect.x0, y: rect.y1 }],
            image_width: self.width, image_height: self.height,
            unit: "original_image_pixel",
            region: rect,
          });
        }
        return;
      }
      if (self.drag && self.drag.moved) {
        viewport.classList.remove("is-panning");
      }
      self.drag = null;
    });

    viewport.addEventListener("click", function (event) {
      if (event.target.classList && event.target.classList.contains("ev-hit")) return;
      self.select(-1);
      self.onSelect(-1);
    });

    viewport.addEventListener("keydown", function (event) {
      var step = 60;
      if (event.key === "+" || event.key === "=") { self.zoomBy(1.25); event.preventDefault(); }
      else if (event.key === "-") { self.zoomBy(1 / 1.25); event.preventDefault(); }
      else if (event.key === "0") { self.fit(); event.preventDefault(); }
      else if (event.key === "ArrowLeft") { self.view.tx += step; self._apply(); event.preventDefault(); }
      else if (event.key === "ArrowRight") { self.view.tx -= step; self._apply(); event.preventDefault(); }
      else if (event.key === "ArrowUp") { self.view.ty += step; self._apply(); event.preventDefault(); }
      else if (event.key === "ArrowDown") { self.view.ty -= step; self._apply(); event.preventDefault(); }
    });

    if (global.ResizeObserver) {
      new ResizeObserver(function () {
        var ratio = self.view.fit ? self.view.scale / self.view.fit : 1;
        self.fit();
        if (ratio !== 1) self.setZoomRatio(ratio);
      }).observe(viewport);
    }
  };

  global.DrawMindEvidence = {
    Viewer: Viewer,
    normalizeQuad: normalizeQuad,
    toQuad: toQuad,
    formatConfidence: formatConfidence
  };
})(typeof window !== "undefined" ? window : this);
